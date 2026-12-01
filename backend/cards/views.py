import json
import logging
import re
from collections import defaultdict

from django.core.cache import cache
from django.db.models import Case, Count, F, IntegerField, OuterRef, Q, QuerySet, Subquery, Sum, Value, When
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, Coalesce
from django.shortcuts import get_object_or_404
from django.http import FileResponse, Http404, HttpResponse, HttpResponseRedirect
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from collection.models import Location, StatusChange
from collection.serializers import LocationSerializer
from collection.services import delete_location
from prices.services import PRICE_RELATED, value_of, values_by_location

from collection.models import CollectionEntry

from .collection import (
    CollectionUnavailable,
    Scope,
    adjust_owned,
    backup_document,
    fetch_export,
    move_owned,
    note_owned,
    reorder_owned,
)
from . import thumbs
from .collection_csv import CsvImportError, apply_import, export_csv, parse_import
from .facets import cached_facets
from .models import BanListEntry, Card, CardChange, KeywordSkill, SyncRun
from .parsing import parse_search_terms
from .printings import CUSTOM_ID_START
from .query import FIELDS, QueryError, fields_schema, params_to_tree, tree_to_q
from .serializers import (
    card_from_ref, card_ref,
    BanListEntrySerializer, CardDetailSerializer, KeywordSkillSerializer, CardListSerializer, SearchRequestSerializer,
    CardChangeSerializer, SyncRunSerializer,
)
from history.recorder import describe, recorded

from .tasks import LOCK_KEY as SYNC_LOCK_KEY
from .tasks import sync_cards

logger = logging.getLogger(__name__)

NATURAL = ["series", "set_number", "collector_number", "card_number", "id"]
# Orden de series en «Card Number»: primero BT (colecciones principales), luego el resto (DB, EB, EX, SD, TB, XD) y al final Promos (P).
SERIES_RANK = Case(
    When(series="BT", then=Value(0)),
    When(series="P", then=Value(2)),
    default=Value(1),
    output_field=IntegerField(),
)
ORDERINGS = {
    "number": NATURAL,
    "name": ["name", *NATURAL],
    "energy": ["energy", *NATURAL],
    "power": ["power", *NATURAL],
    "newest": ["-_newest_id", "-collector_number", "id"],
}


def _with_newest_id(qs: QuerySet) -> QuerySet:
    """Id de referencia para «Newest» / «Oldest».

    Las cartas de Bandai TCG+ y las provisionales de una colección nueva (`official_site`, p. ej. BT32)
    usan su propio `id`. Las impresiones propias (`id >= CUSTOM_ID_START`: Pre-Release, Event Pack…) van
    junto a su carta base de Bandai (`custom_printing_of`) o, si esa carta tampoco está en TCG+ (promos
    antiguas sueltas), junto a la carta anterior de su misma serie."""
    base_id = Cast(KeyTextTransform("custom_printing_of", "raw"), output_field=IntegerField())
    prev_bandai = Subquery(
        Card.objects.annotate(_sn=Coalesce("set_number", Value(-1)))
        .filter(
            id__lt=CUSTOM_ID_START,
            series=OuterRef("series"),
            _sn=Coalesce(OuterRef("set_number"), Value(-1)),
            collector_number__lte=OuterRef("collector_number"),
        )
        .order_by("-collector_number", "id")
        .values("id")[:1],
        output_field=IntegerField(),
    )
    return qs.annotate(
        _newest_id=Case(
            When(Q(id__lt=CUSTOM_ID_START) | Q(raw__has_key="official_site"), then=F("id")),
            default=Coalesce(base_id, prev_bandai, F("id")),
            output_field=IntegerField(),
        )
    )


def apply_ordering(qs: QuerySet, ordering: str | None) -> QuerySet:
    ordering = (ordering or "number").strip()
    desc = ordering.startswith("-")
    key = ordering.lstrip("-")
    fields = ORDERINGS.get(key)
    if not fields:
        raise ValidationError({"ordering": f"Valid values: {', '.join(ORDERINGS)} (prefix - for descending)"})
    if key == "number":
        # Primero BT (colecciones principales), luego el resto (DB, EB, EX, SD, TB, XD) y al final Promos (P).
        order_fn = (lambda expr: expr.desc(nulls_last=True)) if desc else (lambda expr: expr.asc(nulls_last=True))
        return qs.order_by(
            SERIES_RANK.asc(),
            F("series").asc(nulls_last=True),
            order_fn(F("set_number")),
            order_fn(F("collector_number")),
            order_fn(F("card_number")),
            order_fn(F("id")),
        )
    if key == "newest":
        qs = _with_newest_id(qs)
    exprs = []
    for name in fields:
        field_desc = name.startswith("-") != desc
        expr = F(name.lstrip("-"))
        exprs.append(expr.desc(nulls_last=True) if field_desc else expr.asc(nulls_last=True))
    return qs.order_by(*exprs)


def text_search(q: str | None) -> Q:
    """Busca por palabras en nombre, número y texto, ignorando corchetes y mayúsculas.

    Todas las palabras han de aparecer (AND), así 'goku barrier' ya devuelve resultados.
    Admite "frase exacta" entre comillas y -palabra (o -"frase") para excluir.
    'it gains Barrier' encuentra '... it gains [Barrier]'.
    """
    included, excluded = parse_search_terms(q)
    condition = Q()
    for term in included:
        condition &= Q(search_text__contains=term)
    for term in excluded:
        condition &= ~Q(search_text__contains=term)
    return condition


def build_queryset(q: str | None, tree: dict | None, extra: dict | None = None) -> QuerySet:
    try:
        condition = tree_to_q(tree) & tree_to_q(extra)
    except QueryError as exc:
        raise ValidationError({"query": str(exc)}) from exc
    return Card.objects.filter(condition & text_search(q))


def parse_query_param(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValidationError({"query": f"Invalid JSON: {exc}"}) from exc


class CardViewSet(viewsets.ReadOnlyModelViewSet):
    """Listado y detalle de cartas.

    GET  /api/cards/?color=Red&energy_max=3&keyword=Barrier&q=goku&ordering=-power
    POST /api/cards/search/ {"q": "...", "query": {árbol}, "ordering": "power", "page": 1}
    """

    def get_serializer_class(self):
        return CardDetailSerializer if self.action == "retrieve" else CardListSerializer

    def get_queryset(self):
        if self.action == "retrieve":
            return Card.objects.select_related(*PRICE_RELATED)
        params = self.request.query_params
        qs = build_queryset(params.get("q"), parse_query_param(params.get("query")), params_to_tree(params))
        return apply_ordering(qs, params.get("ordering"))

    @extend_schema(
        parameters=[
            OpenApiParameter("q", str, description="Free-text search"),
            OpenApiParameter("query", str, description="Condition tree as JSON"),
            OpenApiParameter("ordering", str, description="number, name, energy, power, newest (- = desc)"),
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(parameters=[OpenApiParameter("updated_since", str, description="ISO 8601: only cards created or changed since then")])
    @action(detail=False)
    def export(self, request):
        """Registros originales de Bandai TCG+ (el mismo formato que cartas_dbs.json).

        Lo usa DragonBall-CameraCardChecker para mantener su catálogo al día sin
        hablar directamente con Bandai: GET /api/cards/export/?updated_since=…
        """
        qs = Card.objects.order_by("id")
        raw_since = request.query_params.get("updated_since")
        if raw_since:
            since = parse_datetime(raw_since)
            if since is None:
                raise ValidationError({"updated_since": "Invalid ISO 8601 date"})
            qs = qs.filter(updated_at__gte=since)
        return Response({
            "generated_at": timezone.now().isoformat(),
            "count": qs.count(),
            "results": list(qs.values_list("raw", flat=True)),
        })

    @extend_schema(request=SearchRequestSerializer, responses=CardListSerializer(many=True))
    @action(detail=False, url_path=r"ref/(?P<ref>[^/]+)")
    def ref(self, request, ref=None):
        """GET /api/cards/ref/BT20-149-2/ → el id de esa impresión (para los enlaces ?card=)."""
        card = card_from_ref(ref)
        if card is None:
            return Response({"detail": "No card with that number"}, status=status.HTTP_404_NOT_FOUND)
        return Response({"id": card.id, "ref": card_ref(card)})

    @action(detail=False, methods=["post"])
    def search(self, request):
        body = SearchRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        scope = collection_scope(data.get("scope"), data.get("location"), data.get("fake"), data.get("include_fakes"))

        qs = build_queryset(data.get("q"), data.get("query"))
        ordering = (data.get("ordering") or "number").strip()
        if scope is not None:
            qs = qs.filter(id__in=scope.card_ids())
        if data.get("ids") is not None:
            qs = qs.filter(id__in=data["ids"])
        if scope is not None and ordering.lstrip("-") == "quantity":
            # Por copias (solo en Mi colección); desempate por número de carta.
            natural = apply_ordering(qs, "number").query.order_by
            qs = scope.with_quantity(qs).order_by("-owned_qty" if ordering.startswith("-") else "owned_qty", *natural)
        elif scope is not None and ordering == "position" and scope.location_id is not None:
            # «Mi orden»: el que el usuario ha dado a las cartas de esa ubicación.
            natural = apply_ordering(qs, "number").query.order_by
            qs = scope.with_position(qs).order_by("owned_pos", *natural)
        else:
            qs = apply_ordering(qs, ordering)

        size, number = data["page_size"], data["page"]
        total = qs.count()
        page = qs.select_related(*PRICE_RELATED)[(number - 1) * size: number * size]
        items = CardListSerializer(page, many=True).data
        response = {
            "count": total,
            "page": number,
            "page_size": size,
            "pages": max(1, -(-total // size)),
            "results": items,
        }
        if scope is not None:
            details = scope.details([c["id"] for c in items])
            response["results"] = [{**c, **details.get(c["id"], {})} for c in items]
            response["total_copies"] = scope.total_copies(qs)
            # Valor de lo que se ve (con los filtros): solo copias auténticas.
            response["value"] = value_of(scope.entries.filter(card_id__in=qs.order_by().values("id")))
            # Las copias apuntan al catálogo (clave ajena): ya no puede haber cartas que falten.
            response["missing"] = []
        else:
            # Buscador: tus copias de las cartas de la página (insignia ×N y añadir desde la ficha).
            details = Scope().details([c["id"] for c in items])
            response["results"] = [{**c, **details.get(c["id"], {})} for c in items]
        return Response(response)


class FieldsView(APIView):
    """Campos filtrables, su tipo y los operadores permitidos (para construir la UI)."""

    def get(self, request):
        return Response(fields_schema())


class FacetsView(APIView):
    """GET: valores y recuentos globales. POST {q, query}: recuentos dentro de la búsqueda actual."""

    def get(self, request):
        scope = collection_scope(
            request.query_params.get("scope"),
            request.query_params.get("location"),
            request.query_params.get("fake"),
            request.query_params.get("include_fakes"),
        )
        if scope is None:
            return Response(cached_facets(Card.objects.all()))
        # Ámbito Mi colección: la huella de sus copias en la clave de caché.
        return Response(cached_facets(Card.objects.filter(id__in=scope.card_ids()), {"owned": scope.fingerprint()}))

    def post(self, request):
        """Body: {q, query, only?: [campos], scope?: "collection"}. `only` limita el cálculo a esos campos."""
        q, tree = request.data.get("q"), request.data.get("query")
        only = request.data.get("only") or None
        if only is not None and (not isinstance(only, list) or any(k not in FIELDS for k in only)):
            raise ValidationError({"only": "Invalid field list"})
        scope = collection_scope(
            request.data.get("scope"), request.data.get("location"), request.data.get("fake"),
            request.data.get("include_fakes"),
        )
        qs, payload = build_queryset(q, tree), {"q": q, "query": tree}
        if scope is not None:
            qs, payload["owned"] = qs.filter(id__in=scope.card_ids()), scope.fingerprint()
        return Response(cached_facets(qs, payload, only))


class KeywordSkillsView(APIView):
    """Keyword skills oficiales con su texto, las variantes que existen en las cartas
    ('Over Realm X' -> 'Over Realm 3', 'Over Realm 4'…) y un mapa alias -> nombre oficial
    para poner tooltips en el texto de las cartas."""

    def get(self, request):
        from django.core.cache import cache

        from .facets import _array_counts
        from .importer import FACETS_VERSION_KEY
        from .skills import DECK_RULES, Catalog

        key = f"keyword-skills:v{cache.get(FACETS_VERSION_KEY) or 0}"
        data = cache.get(key)
        if data is None:
            from .parsing import normalize_keyword

            catalog = Catalog.from_db()
            rows = KeywordSkill.objects.all()
            variants: dict[str, list[dict]] = {}
            aliases: dict[str, str] = {}
            qs = Card.objects.all()
            for item in _array_counts(qs, "keywords"):
                name = catalog.official_name(item["value"])
                variants.setdefault(name, []).append(item)
                aliases[item["value"]] = name
            for item in _array_counts(qs, "keyword_mentions"):
                aliases.setdefault(item["value"], catalog.official_name(item["value"]))
            for base, entry in catalog.prefixes:
                aliases.setdefault(normalize_keyword(base), entry["name"])
            first = rows.first()
            data = {
                "updated": first.list_updated if first else "",
                "source": first.source if first else "",
                "skills": [
                    {"name": e["name"], "category": e["category"], "description": e["description"], "order": e["order"]}
                    for e in catalog.entries
                ],
                "variants": {k: sorted(v, key=lambda x: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", x["value"])]) for k, v in variants.items() if len(v) > 1},
                "aliases": aliases,
                "deck_rules": DECK_RULES,
            }
            cache.set(key, data, 60 * 60 * 24)
        return Response(data)


class BanListView(APIView):
    """Lista oficial de cartas prohibidas y limitadas."""

    def get(self, request):
        entries = BanListEntry.objects.all()
        first = entries.first()
        return Response({
            "updated": first.list_updated if first else "",
            "source": first.source if first else "",
            "fetched_at": first.fetched_at if first else None,
            "entries": BanListEntrySerializer(entries, many=True).data,
        })


CHANGES_PAGE_SIZE = 60


class HealthView(APIView):
    """Estado del sistema: base de datos, Redis, workers, syncs y listas oficiales (ver cards/health.py).

    200 si todo va bien o solo hay avisos ("degraded"); 503 si falla algo crítico ("down")."""

    def get(self, request):
        from .health import system_health

        data = system_health()
        return Response(data, status=status.HTTP_503_SERVICE_UNAVAILABLE if data["status"] == "down" else 200)


class ChangesView(APIView):
    """Novedades: cambios reales detectados en los syncs, del más reciente al más antiguo.

    ?kind=new,banned… filtra por tipo; ?page=N pagina (60 por página)."""

    def get(self, request):
        qs = CardChange.objects.select_related("card")
        kinds = [k for k in (request.query_params.get("kind") or "").split(",") if k]
        if kinds:
            qs = qs.filter(kind__in=kinds)
        try:
            page = max(1, int(request.query_params.get("page") or 1))
        except ValueError:
            page = 1
        total = qs.count()
        start = (page - 1) * CHANGES_PAGE_SIZE
        counts = dict(
            CardChange.objects.values_list("kind").annotate(n=Count("id")).values_list("kind", "n")
        )
        return Response({
            "count": total,
            "page": page,
            "pages": max(1, -(-total // CHANGES_PAGE_SIZE)),
            "kinds": [{"kind": k, "label": label, "count": counts.get(k, 0)} for k, label in CardChange.Kind.choices],
            "results": CardChangeSerializer(qs[start:start + CHANGES_PAGE_SIZE], many=True).data,
        })


class ChangesCountView(APIView):
    """Cuántas novedades hay desde una fecha (?since=ISO): el aviso de la cabecera."""

    def get(self, request):
        since = parse_datetime(request.query_params.get("since") or "")
        qs = CardChange.objects.all()
        if since:
            qs = qs.filter(created_at__gt=since)
        latest = CardChange.objects.order_by("-created_at").values_list("created_at", flat=True).first()
        return Response({"count": qs.count(), "latest": latest})


class SyncRunViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Historial de sincronizaciones con Bandai. POST {full?}: lanza una (botón «Sync now» de Tools).

    Sin login, como el resto de la web (la usa una sola persona en casa). Si ya hay una en marcha, 409.
    """

    queryset = SyncRun.objects.all()
    serializer_class = SyncRunSerializer
    permission_classes = [permissions.AllowAny]

    def create(self, request):
        if cache.get(SYNC_LOCK_KEY):
            return Response({"detail": "A sync is already running."}, status=status.HTTP_409_CONFLICT)
        full = str(request.data.get("full", "false")).lower() in {"1", "true", "yes"}
        result = sync_cards.delay(full=full)
        return Response({"task_id": result.id, "full": full}, status=status.HTTP_202_ACCEPTED)



def _bool(value, name: str) -> bool | None:
    """true/false (también "1"/"0" en la query string); None si no viene."""
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        return value
    if str(value).lower() in ("1", "true", "yes"):
        return True
    if str(value).lower() in ("0", "false", "no"):
        return False
    raise ValidationError({name: "Must be true or false"})


def collection_scope(request_scope: str | None, location=None, fake=None, include_fakes=None) -> Scope | None:
    """Mi colección si el ámbito es "collection" (o None).

    Por defecto solo cuentan las copias auténticas; `include_fakes=true` suma
    también las falsas y `fake=true` deja solo las falsas. `location` limita a
    una ubicación.
    """
    if request_scope != "collection":
        return None
    location_id = None
    if location not in (None, ""):
        try:
            location_id = int(location)
        except (TypeError, ValueError):
            raise ValidationError({"location": "Must be a location id"}) from None
    only_fakes = bool(_bool(fake, "fake"))
    return Scope(location_id, with_fakes=only_fakes or bool(_bool(include_fakes, "include_fakes")), only_fakes=only_fakes)


def collection_error(exc: CollectionUnavailable) -> Response:
    return Response({**exc.data, "detail": str(exc)}, status=exc.status)


class MyCollectionView(APIView):
    """Resumen de Mi colección: totales y cartas escaneadas que este catálogo aún no tiene."""

    def get(self, request):
        scope = Scope(with_fakes=True)
        cards = CardListSerializer(
            Card.objects.filter(id__in=scope.card_ids()).select_related(*PRICE_RELATED), many=True
        ).data
        details = scope.details([c["id"] for c in cards])
        return Response({
            "total_cards": len(cards),
            "total_copies": sum(d["quantity"] for d in details.values()),
            "missing": [],
            "results": [{**c, **details.get(c["id"], {})} for c in cards],
        })


def _int(value, name: str, required: bool = True) -> int | None:
    if value in (None, "") and not required:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValidationError({name: "Must be an integer"}) from None


def _known_card(card_id: int) -> None:
    if not Card.objects.filter(id=card_id).exists():
        raise ValidationError({"card_id": "Unknown card"})


class MyCollectionAdjustView(APIView):
    """Botones − / + de Mi colección: POST {card_id, delta, location?} (delta entre -10 y 10, distinto de 0).

    Sin `location`, + suma a "Sin ubicar" y − quita de "Sin ubicar" (o de la única
    ubicación con copias); si están repartidas, 409 con el reparto para elegir.
    """

    @recorded("adjust", group_key=lambda r, *a: f"adjust:{r.data.get('card_id')}:{r.data.get('location')}:{r.data.get('fake')}")
    def post(self, request):
        card_id, delta = _int(request.data.get("card_id"), "card_id"), _int(request.data.get("delta"), "delta")
        location = _int(request.data.get("location"), "location", required=False)
        fake = _bool(request.data.get("fake"), "fake")
        if delta == 0 or abs(delta) > 10:
            raise ValidationError({"delta": "Between -10 and 10, not 0"})
        _known_card(card_id)
        try:
            return Response({"card_id": card_id, **adjust_owned(card_id, delta, location, fake)})
        except CollectionUnavailable as exc:
            return collection_error(exc)


class MyCollectionMoveView(APIView):
    """Mover copias entre ubicaciones: POST {card_id, source, target, quantity, source_fake?, target_fake?}.

    Con source == target y target_fake distinto de source_fake, marca copias como falsas o auténticas.
    """

    @recorded("move")
    def post(self, request):
        card_id = _int(request.data.get("card_id"), "card_id")
        source, target = _int(request.data.get("source"), "source"), _int(request.data.get("target"), "target")
        quantity = _int(request.data.get("quantity"), "quantity")
        if quantity < 1:
            raise ValidationError({"quantity": "At least 1"})
        _known_card(card_id)
        try:
            source_fake = bool(_bool(request.data.get("source_fake"), "source_fake"))
            target_fake = _bool(request.data.get("target_fake"), "target_fake")
            note_line = str(request.data.get("note_line") or "")[:200] or None
            return Response({"card_id": card_id, **move_owned(card_id, source, target, quantity, source_fake, target_fake, note_line)})
        except CollectionUnavailable as exc:
            return collection_error(exc)


class MyCollectionNoteView(APIView):
    """Nota de las copias de una carta en una ubicación: POST {card_id, location, notes, fake?}."""

    @recorded("note", group_key=lambda r, *a: f"note:{r.data.get('card_id')}:{r.data.get('location')}")
    def post(self, request):
        card_id, location = _int(request.data.get("card_id"), "card_id"), _int(request.data.get("location"), "location")
        notes = str(request.data.get("notes") or "")[:500]
        _known_card(card_id)
        try:
            fake = bool(_bool(request.data.get("fake"), "fake"))
            return Response({"card_id": card_id, **note_owned(card_id, location, notes, fake)})
        except CollectionUnavailable as exc:
            return collection_error(exc)


class MyCollectionReorderView(APIView):
    """«Mi orden»: POST {location, card_ids: [en el orden deseado]} (arrastrar cartas en una ubicación)."""

    @recorded("reorder", group_key=lambda r, *a: f"reorder:{r.data.get('location')}")
    def post(self, request):
        location = _int(request.data.get("location"), "location")
        ids = request.data.get("card_ids")
        if not isinstance(ids, list) or not ids or len(ids) > 500:
            raise ValidationError({"card_ids": "List of card ids (1-500)"})
        card_ids = [_int(i, "card_ids") for i in ids]
        try:
            reorder_owned(location, card_ids)
        except CollectionUnavailable as exc:
            return collection_error(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)


LOCATION_FIELDS = ("name", "kind", "status", "notes", "position", "binder_rows", "binder_cols")


def deck_leaders() -> dict[int, dict]:
    """Líder de cada mazo: su carta LEADER (las Z-Leader no se despiertan), con la imagen
    de su cara despertada. Si hubiera varias, la auténtica y con más copias."""
    best: dict[int, tuple] = {}
    rows = CollectionEntry.objects.filter(location__kind="deck", card__card_type="LEADER").values_list(
        "location_id", "card_id", "fake", "quantity"
    )
    for location_id, card_id, fake, quantity in rows:
        rank = (not fake, quantity, -card_id)
        if location_id not in best or rank > best[location_id][0]:
            best[location_id] = (rank, card_id)
    # Mazos sin su líder en la caja (p. ej. en el histórico): el de su última lista guardada.
    from decks.models import DeckVersionCard

    for location_id, card_id in (
        DeckVersionCard.objects.filter(version__deck__kind="deck", card__card_type="LEADER")
        .exclude(version__deck_id__in=list(best))
        .order_by("version__deck_id", "-version__number")
        .values_list("version__deck_id", "card_id")
    ):
        best.setdefault(location_id, ((), card_id))
    cards = Card.objects.only("id", "card_number", "name", "back_name", "image_url", "back_image_url", "colors").in_bulk(
        [card_id for _, card_id in best.values()]
    )
    return {
        location_id: {
            "id": card.id,
            "card_number": card.card_number,
            "name": card.back_name or card.name,
            "image": card.back_image_url or card.image_url,
            "awakened": bool(card.back_image_url),
            "colors": card.colors,
        }
        for location_id, (_, card_id) in best.items()
        if (card := cards.get(card_id))
    }


def history_list_sizes() -> dict[int, int]:
    """Mazos del histórico: cuántas copias tenía su última lista guardada."""
    from decks.models import DeckVersion

    sizes: dict[int, int] = {}
    versions = (
        DeckVersion.objects.filter(deck__kind="deck", deck__status="parked")
        .order_by("deck_id", "-number")
        .annotate(total=Sum("cards__quantity"))
        .values_list("deck_id", "total")
    )
    for deck_id, total in versions:
        sizes.setdefault(deck_id, total or 0)
    return sizes


def status_logs() -> dict[int, list[dict]]:
    """Registro de uso de cada mazo (pasos al histórico y vueltas), del más reciente al más antiguo."""
    logs: dict[int, list[dict]] = {}
    for change in StatusChange.objects.all():
        logs.setdefault(change.location_id, []).append(
            {"status": change.status, "at": change.at, "copies": change.copies}
        )
    return logs


def deck_issues() -> dict[int, dict]:
    """Por mazo: cartas prohibidas y limitadas con más de una copia (solo las auténticas)."""
    rows = (
        CollectionEntry.objects.filter(location__kind="deck", fake=False, card__legality__in=["banned", "limited"])
        .values("location_id", "card__card_number", "card__legality")
        .annotate(copies=Sum("quantity"))
    )
    issues: dict[int, dict] = {}
    for row in rows:
        found = issues.setdefault(row["location_id"], {"banned": [], "limited": []})
        if row["card__legality"] == "banned":
            found["banned"].append(row["card__card_number"])
        elif row["copies"] > 1:
            found["limited"].append(row["card__card_number"])
    return {k: v for k, v in issues.items() if v["banned"] or v["limited"]}


class LocationsView(APIView):
    """Ubicaciones de Mi colección: GET lista con totales (y el líder de cada mazo), POST crea."""

    def get(self, request):
        locations = LocationSerializer.listing()
        has_decks = any(loc["kind"] == "deck" for loc in locations)
        leaders, issues = (deck_leaders(), deck_issues()) if has_decks else ({}, {})
        listed, logs = (history_list_sizes(), status_logs()) if has_decks else ({}, {})
        values = values_by_location()
        return Response([
            {**loc, "leader": leaders.get(loc["id"]), "issues": issues.get(loc["id"]), "last_list": listed.get(loc["id"]),
             "status_log": logs.get(loc["id"], []), "value": values.get(loc["id"], 0)}
            for loc in locations
        ])

    @recorded("location")
    def post(self, request):
        body = LocationSerializer(data={k: request.data[k] for k in LOCATION_FIELDS if k in request.data})
        body.is_valid(raise_exception=True)
        return Response(LocationSerializer(body.save()).data, status=status.HTTP_201_CREATED)


class LocationDetailView(APIView):
    """PATCH renombra o cambia el tipo; DELETE la borra (sus copias vuelven a "Sin ubicar")."""

    @recorded("location")
    def patch(self, request, pk: int):
        location = Location.objects.filter(pk=pk).first()
        if location is None:
            return Response({"detail": "Unknown location"}, status=status.HTTP_404_NOT_FOUND)
        body = LocationSerializer(location, data={k: request.data[k] for k in LOCATION_FIELDS if k in request.data},
                                  partial=True)
        body.is_valid(raise_exception=True)
        body.save()
        return Response(next(loc for loc in LocationSerializer.listing() if loc["id"] == pk))

    @recorded("location_delete")
    def delete(self, request, pk: int):
        location = Location.objects.filter(pk=pk).first()
        if location is None:
            return Response({"detail": "Unknown location"}, status=status.HTTP_404_NOT_FOUND)
        try:
            delete_location(location)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MyCollectionBackupView(APIView):
    """Descarga la colección como JSON (botón "Descargar copia" de Mi colección)."""

    def get(self, request):
        from collection.models import Want

        entries, locations = fetch_export(), LocationSerializer.listing()
        wants = [{"bandai_id": card_id, "card_number": number, "name": name, "quantity": qty}
                 for card_id, number, name, qty in Want.objects.values_list("card_id", "card__card_number", "card__name", "quantity")]
        now = timezone.localtime()
        doc = backup_document(entries, now.isoformat(timespec="seconds"), locations, wants)
        # Una ubicación y una carta por línea: ocupa poco y se puede leer o comparar a simple vista.
        def block(items):
            return ",\n".join(json.dumps(i, ensure_ascii=False, separators=(",", ":")) for i in items)

        head = json.dumps({k: v for k, v in doc.items() if k not in ("locations", "cards", "wants")}, ensure_ascii=False)[:-1]
        wants = f'[\n{block(doc["wants"])}\n]' if doc["wants"] else "[]"
        body = (f'{head},\n"locations": [\n{block(doc["locations"])}\n],\n"cards": [\n{block(doc["cards"])}\n],\n'
                f'"wants": {wants}}}\n')
        response = HttpResponse(body, content_type="application/json; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="my-collection-{now:%Y-%m-%d}.json"'
        return response


class MyCollectionCsvView(APIView):
    """Mi colección en CSV para hojas de cálculo (botón "Descargar CSV")."""

    def get(self, request):
        now = timezone.localtime()
        response = HttpResponse(export_csv(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="my-collection-{now:%Y-%m-%d}.csv"'
        return response


class MyCollectionImportView(APIView):
    """Importa un CSV sumando copias. Body: {csv: texto, apply: bool}.

    Sin `apply` devuelve la vista previa; con `apply` suma las filas reconocidas.
    Nunca borra copias."""

    @recorded("csv_import", restore_point=True)
    def post(self, request):
        text = request.data.get("csv")
        if not isinstance(text, str) or not text.strip():
            return Response({"detail": "The CSV content is missing"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            if request.data.get("apply"):
                return Response({"applied": apply_import(text)})
            return Response(parse_import(text))
        except CsvImportError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class MyCollectionRestoreView(APIView):
    """Restaura Mi colección desde la copia JSON de «Descargar copia», SUSTITUYENDO las copias actuales.
    Body: {backup: el JSON de la copia, apply: bool}. Sin `apply` devuelve la vista previa (qué se quita, qué
    se añade, qué ubicaciones se crean o se vacían); con `apply` lo aplica todo de una vez."""

    @recorded("restore", restore_point=True)
    def post(self, request):
        from collection import restore

        doc = request.data.get("backup")
        try:
            if request.data.get("apply"):
                return Response({"applied": restore.apply(doc)})
            return Response(restore.preview(doc))
        except restore.RestoreError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


def card_thumb(request, card_id: int, version: str):
    """Miniatura WebP de una carta (se genera la primera vez). Si no se puede, la imagen original."""
    card = Card.objects.filter(id=card_id).only("id", "image_url").first()
    if card is None or not card.image_url:
        raise Http404
    if version != thumbs.version(card.image_url):
        # Imagen cambiada desde que se pidió la página: a la URL de la nueva.
        return HttpResponseRedirect(thumbs.thumb_url(card.id, card.image_url))
    try:
        path = thumbs.make_thumb(card.id, card.image_url)
    except Exception:  # noqa: BLE001 - sin miniatura, la imagen de siempre
        logger.warning("Thumbnail of %s failed", card_id, exc_info=True)
        return HttpResponseRedirect(card.image_url)
    response = FileResponse(open(path, "rb"), content_type="image/webp")
    response["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


class WantIdsView(APIView):
    """Las cartas que quiero comprar: {id de carta: copias} (para marcarlas en el buscador y en la ficha)."""

    def get(self, request):
        from collection.models import Want

        return Response({"wants": dict(Want.objects.values_list("card_id", "quantity"))})


class WantsPdfView(APIView):
    """Mis wants en PDF (para pasarlas por WhatsApp). ?q= filtra por nombre o número y ?sort= recent | number | price,
    como en la página Wants."""

    def get(self, request):
        from collection import wants_pdf
        from collection.models import Want
        from prices.services import PRICE_RELATED, card_price

        q = (request.query_params.get("q") or "").strip().lower()
        sort = request.query_params.get("sort") or "recent"
        rows = []
        for w in Want.objects.select_related("card", *(f"card__{r}" for r in PRICE_RELATED)).order_by("-created_at", "card_id"):
            card = w.card
            if q and q not in f"{card.name} {card.card_number}".lower():
                continue
            price = card_price(card)
            rows.append({"card": card, "quantity": w.quantity, "eur": price["eur"] if price else None})
        if sort == "number":
            rows.sort(key=lambda r: wants_pdf.natural(r["card"].card_number))
        elif sort == "price":
            rows.sort(key=lambda r: -(r["eur"] if r["eur"] is not None else -1))
        now = timezone.localtime()
        response = HttpResponse(wants_pdf.render(rows), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="my-wants-{now:%Y-%m-%d}.pdf"'
        return response


class WantsView(APIView):
    """Mis wants (cartas que quiero comprar). GET: la lista, con lo que tengo de cada una y el precio aproximado.
    POST {bandai_id, quantity}: cuántas copias quiero (0 la quita)."""

    def get(self, request):
        from collection.models import CollectionEntry, Want

        from .serializers import CardListSerializer

        wants = list(Want.objects.select_related("card").order_by("-created_at", "card_id"))
        numbers = {w.card.card_number for w in wants}
        owned, owned_number = defaultdict(int), defaultdict(int)
        for card_id, number, qty in CollectionEntry.objects.filter(card__card_number__in=numbers, fake=False).values_list(
            "card_id", "card__card_number", "quantity"
        ):
            owned[card_id] += qty
            owned_number[number] += qty
        catalog = {c["id"]: c for c in CardListSerializer([w.card for w in wants], many=True).data}
        rows = []
        for w in wants:
            price = (catalog[w.card_id].get("price") or {}).get("eur")
            rows.append({
                "bandai_id": w.card_id, "quantity": w.quantity, "added_at": w.created_at,
                # Copias auténticas que ya tengo de esta impresión y de otras impresiones de la carta.
                "owned": owned[w.card_id], "owned_other_prints": owned_number[w.card.card_number] - owned[w.card_id],
                "cost": round(price * w.quantity, 2) if price is not None else None,
            })
        return Response({
            "wants": rows,
            "copies": sum(r["quantity"] for r in rows),
            "cost": round(sum(r["cost"] or 0 for r in rows), 2),
            "without_price": sum(1 for r in rows if r["cost"] is None),
            "catalog": catalog,
        })

    def post(self, request):
        from collection.models import Want

        try:
            card_id, quantity = int(request.data.get("bandai_id")), int(request.data.get("quantity"))
        except (TypeError, ValueError):
            return Response({"detail": "Say which card and how many copies"}, status=status.HTTP_400_BAD_REQUEST)
        if not 0 <= quantity <= 99:
            return Response({"detail": "Between 0 and 99 copies"}, status=status.HTTP_400_BAD_REQUEST)
        if not Card.objects.filter(id=card_id).exists():
            return Response({"detail": "Unknown card"}, status=status.HTTP_404_NOT_FOUND)
        if quantity == 0:
            Want.objects.filter(card_id=card_id).delete()
        else:
            Want.objects.update_or_create(card_id=card_id, defaults={"quantity": quantity})
        return Response({"bandai_id": card_id, "quantity": quantity})


class BinderView(APIView):
    """Vista de archivador: páginas, qué hay en cada bolsillo y lo sin colocar (las posiciones viven en las notas)."""

    def get(self, request, pk):
        from collection import binder

        try:
            payload = binder.data(pk)
        except binder.BinderError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_404_NOT_FOUND)
        params = request.query_params
        return Response(_binder_catalog(payload, params.get("pages"), params.get("tray") == "1"))


class BinderActionView(APIView):
    """Mover copias (`move`) o una página (`move_page`), meter (`insert_page`) o quitar (`delete_page`) una, o juntar
    las copias sueltas con su carta (`stack`)."""

    @recorded("binder")
    def post(self, request, pk, action):
        from collection import binder

        body = request.data
        name = Location.objects.filter(pk=pk).values_list("name", flat=True).first() or "?"
        describe({"move": f"Binder “{name}”: moved {'1 copy' if body.get('one') else 'a pocket'}",
                  "stack": f"Binder “{name}”: stacked loose copies",
                  "insert-page": f"Binder “{name}”: added page {body.get('page')}",
                  "delete-page": f"Binder “{name}”: deleted page {body.get('page')}",
                  "move-page": f"Binder “{name}”: moved page {body.get('page')} → {body.get('to')}"}.get(action, f"Binder “{name}”"))
        try:
            if action == "move":
                payload = binder.move(pk, body.get("source") or {}, body.get("target"), bool(body.get("one")))
            elif action == "stack":
                payload = binder.stack(pk)
            elif action == "insert-page":
                payload = binder.insert_page(pk, int(body.get("page") or 0))
            elif action == "delete-page":
                payload = binder.delete_page(pk, int(body.get("page") or 0))
            elif action == "move-page":
                payload = binder.move_page(pk, int(body.get("page") or 0), int(body.get("to") or 0))
            else:
                return Response({"detail": "Unknown action"}, status=status.HTTP_404_NOT_FOUND)
        except (binder.BinderError, ValueError, TypeError) as exc:
            return Response({"detail": str(exc) or "Invalid request"}, status=status.HTTP_400_BAD_REQUEST)
        return Response(_binder_catalog(payload, body.get("pages"), bool(body.get("tray"))))


def _binder_catalog(payload: dict, pages=None, tray: bool = True) -> dict:
    """Recorta la respuesta a lo que se ve y añade lo justo de cada carta (número, nombre e imagen).

    `pages` («48,49» o una lista): solo los bolsillos de esas páginas (vacío: ninguno; sin él: todas). `tray`:
    también las cartas de lo sin colocar (si no, solo sus filas, para los totales).
    """
    from .thumbs import thumb_url

    if pages is not None:
        wanted = set()
        for p in (pages.split(",") if isinstance(pages, str) else pages if isinstance(pages, list) else []):
            try:
                wanted.add(int(p))
            except (TypeError, ValueError):
                continue
        payload = {**payload, "slots": [s for s in payload["slots"] if s["page"] in wanted]}
    ids = {s["bandai_id"] for s in payload["slots"]} | ({u["bandai_id"] for u in payload["unplaced"]} if tray else set())
    cards = Card.objects.filter(id__in=ids).values("id", "card_number", "name", "image_url")
    return {**payload, "catalog": {c["id"]: {**c, "thumb_url": thumb_url(c["id"], c["image_url"])} for c in cards}}


class PrintingReviewView(APIView):
    """Tools → Printings review: versiones que tiene DeckPlanet y quizá nosotros no, por carta.

    GET ?series=&kind=&mark=pending|missing|have|ignore&q=&page=: las cartas (con sus versiones de allí y las
    nuestras) y el recuento de marcas."""

    PAGE = 40

    def get(self, request):
        from collections import Counter

        from .models import ExternalPrinting
        from .thumbs import thumb_url

        p = request.query_params
        qs = ExternalPrinting.objects.all()
        totals = Counter(qs.values_list("mark", flat=True))
        if p.get("series"):
            qs = qs.filter(card_number__startswith=p["series"])
        if p.get("kind"):
            qs = qs.filter(kind=p["kind"])
        if p.get("q"):
            q = p["q"].strip()
            qs = qs.filter(Q(card_number__icontains=q) | Q(name__icontains=q) | Q(code__icontains=q))
        if p.get("mark") in ("check", "event"):
            note = "Check:" if p["mark"] == "check" else "Release Event"
            numbers = qs.filter(mark="", note__startswith=note).values_list("card_number", flat=True)
            qs = qs.filter(card_number__in=numbers)
        elif p.get("mark"):
            mark = "" if p["mark"] == "pending" else p["mark"]
            numbers = qs.filter(mark=mark).values_list("card_number", flat=True)
            qs = qs.filter(card_number__in=numbers)
        order = list(dict.fromkeys(qs.order_by("position").values_list("card_number", flat=True)))
        try:
            page = max(1, int(p.get("page", 1)))
        except ValueError:
            page = 1
        numbers = order[(page - 1) * self.PAGE: page * self.PAGE]
        versions = ExternalPrinting.objects.filter(card_number__in=numbers).order_by("position")
        ours = Card.objects.filter(card_number__in=numbers).values("id", "card_number", "name", "rarity", "card_set", "image_url")
        ours_by: dict[str, list] = {}
        for c in ours:
            ours_by.setdefault(c["card_number"], []).append({**c, "thumb_url": thumb_url(c["id"], c["image_url"])})
        groups: dict[str, dict] = {}
        for v in versions:
            g = groups.setdefault(v.card_number, {"number": v.card_number, "name": v.name, "series": v.series, "kind": v.kind,
                                                  "their_versions": v.their_versions, "our_versions": v.our_versions,
                                                  "theirs": [], "ours": ours_by.get(v.card_number, [])})
            g["theirs"].append({"id": v.id, "code": v.code.split("#")[0], "image_url": v.image_url, "mark": v.mark, "note": v.note})
        all_numbers = ExternalPrinting.objects.values("card_number").distinct().count()
        return Response({
            "results": [groups[n] for n in numbers if n in groups],
            "count": len(order), "page": page, "pages": max(1, -(-len(order) // self.PAGE)),
            "totals": {"cards": all_numbers, "versions": sum(totals.values()), "pending": totals.get("", 0),
                       "missing": totals.get("missing", 0), "have": totals.get("have", 0), "ignore": totals.get("ignore", 0)},
            "series": sorted({n.split("-")[0].rstrip("0123456789") for n in
                              ExternalPrinting.objects.values_list("card_number", flat=True).distinct()}),
        })


class PrintingReviewMarkView(APIView):
    """POST {mark: ""|missing|have|ignore, note?}: marcar una versión de DeckPlanet."""

    def post(self, request, pk):
        from django.utils import timezone

        from .models import ExternalPrinting

        item = get_object_or_404(ExternalPrinting, pk=pk)
        mark = request.data.get("mark", "")
        if mark not in ExternalPrinting.Mark.values:
            return Response({"mark": "pending, missing, have or ignore"}, status=status.HTTP_400_BAD_REQUEST)
        item.mark = mark
        if "note" in request.data:
            item.note = str(request.data.get("note") or "")[:300]
        item.marked_at = timezone.now() if mark else None
        item.save(update_fields=["mark", "note", "marked_at"])
        return Response({"id": item.id, "mark": item.mark, "note": item.note})
