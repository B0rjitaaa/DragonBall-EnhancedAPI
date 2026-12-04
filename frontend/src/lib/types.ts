export type FieldType = 'text' | 'number' | 'enum' | 'array' | 'boolean' | 'flag'

export interface FieldDef {
  key: string
  label: string
  type: FieldType
  group: string
  operators: string[]
  facet: boolean
}

export interface FacetValue {
  value: string | number
  count: number
}

export interface Facet {
  values: FacetValue[]
  min?: number | null
  max?: number | null
}

export interface FacetsResponse {
  total: number
  facets: Record<string, Facet>
}

export interface Condition {
  id: string
  field: string
  operator: string
  value: unknown
  not?: boolean
}

export interface Group {
  id: string
  op: 'and' | 'or'
  not?: boolean
  children: QueryNode[]
}

export type QueryNode = Condition | Group

export const isGroup = (n: QueryNode): n is Group => 'children' in n

/** Precio de Cardmarket en € (ver backend/prices). */
export interface CardPrice {
  /** Precio de la carta: trend (corregido si se dispara), la media de 30 días o, sin ventas, el anuncio más barato. */
  eur: number
  /** Es solo el anuncio más barato (carta sin ventas recientes): menos fiable. */
  is_low: boolean
  /** Precio puesto a mano en la revisión (ningún producto de Cardmarket era el bueno). */
  manual: boolean
  /** Precio dudoso (solo un anuncio, muy caro para su rareza): no cuenta en el valor hasta revisarlo. */
  suspect: boolean
  /** Cuenta en el valor de la colección (con ventas, a mano o confirmado en la revisión). */
  counts: boolean
  /** De dónde sale el precio. */
  source: 'cardmarket' | 'tcgplayer' | 'manual'
  /** Lo que dice cada fuente, en € (TCGplayer, pasado de dólares). */
  cardmarket_eur: number | null
  tcgplayer_eur: number | null
  /** La carta en TCGplayer (si está emparejada). */
  tcg_url: string | null
  /** Solo en el detalle: variación (tanto por uno) a 7 y 30 días. */
  change_7?: number | null
  change_30?: number | null
  trend: number | null
  avg30: number | null
  low: number | null
  /** La carta en Cardmarket, con las ofertas de toda Europa (de donde sale el precio). */
  url: string
  /** La misma, solo con vendedores de España (suelen ser menos y más caros). */
  url_es: string
}

/** Valor de las copias auténticas que se ven en Mi colección. */
export interface CollectionValue {
  /** Lo que tiene ventas en Cardmarket (o precio confirmado o a mano). */
  value: number
  /** Aparte, sin sumar: cartas sin ventas, por lo que pide un vendedor. */
  value_listing: number
  copies_priced: number
  copies_listing: number
  copies_unpriced: number
}

/** Un cambio de precio de una carta (el historial solo guarda los cambios). */
export interface PricePoint {
  date: string
  eur: number
}

/** Una carta del radar de precios, con su precio de hace N días y la variación. */
export interface RadarCard extends CardSummary {
  before: number | null
  change: number | null
}

export interface RadarResponse {
  /** Con qué se compara: el historial propio o, hasta tenerlo, las medias de ventas de Cardmarket. */
  basis: 'history' | 'cardmarket'
  /** Solo en «Mi colección»: el valor cada día del periodo y su variación. */
  value: { series: PricePoint[]; now: number; change: number | null } | null
  days: number
  scope: 'collection' | 'all'
  /** Primer y último día del historial. */
  since: string | null
  updated: string | null
  risers: RadarCard[]
  fallers: RadarCard[]
  expensive: RadarCard[]
}

export interface CardSummary {
  id: number
  card_number: string
  name: string
  image_url: string
  /** Miniatura (WebP, 320 px) para cuadrículas y listas; la ficha usa image_url. */
  thumb_url?: string
  card_type: string
  colors: string[]
  rarity: string
  rarity_code: string
  energy: number | null
  power: number | null
  set_code: string
  card_set: string
  has_back: boolean
  back_name: string
  back_image_url: string
  legality: 'legal' | 'limited' | 'banned'
  legality_since: string
  keyword_skills: string[]
  /** Tiene errata oficial. */
  has_errata: boolean
  /** Número de preguntas/respuestas oficiales (Card Q&A). */
  rulings_count: number
  /** Precio en Cardmarket, o null si no está emparejada o no tiene datos. */
  price?: CardPrice | null
  /** Solo en Mi colección: copias (las de la ubicación filtrada, si hay filtro) y su reparto. */
  quantity?: number
  /** Con filtro de ubicación: copias en total, en todas las ubicaciones. */
  total_quantity?: number
  /** Copias falsas (en total). */
  fakes?: number
  locations?: OwnedLocation[]
}

export type LocationKind = 'deck' | 'binder' | 'storage' | 'other'

/** Copias de una carta en una ubicación (las falsas van en su propia fila). */
export interface OwnedLocation {
  id: number
  name: string
  kind: LocationKind
  quantity: number
  fake: boolean
  notes: string
}

/** Ubicación de Mi colección (mazo, archivador, almacén…) con sus totales. */
export interface Location {
  id: number
  /** Identificador para enlaces (/collection/deck/<uid>). */
  uid: string
  name: string
  kind: LocationKind
  /** Solo cuenta en los mazos: «parked» = en el histórico (sus copias pasan a «Sin ubicar»). */
  status: LocationStatus
  /** Desde cuándo está en el histórico (ISO), o null. */
  parked_at: string | null
  notes: string
  is_default: boolean
  position: number
  /** Archivadores: bolsillos por página (filas × columnas). */
  binder_rows: number
  binder_cols: number
  cards: number
  copies: number
  fakes: number
  /** Solo en mazos: su carta Líder, con la imagen de la cara despertada. */
  leader?: DeckLeader | null
  /** Solo en mazos con problemas: prohibidas y limitadas con más de una copia (números de carta). */
  issues?: { banned: string[]; limited: string[] } | null
  /** Solo en mazos del histórico: copias de su última lista guardada. */
  last_list?: number | null
  /** Valor en € de sus copias auténticas (Cardmarket). */
  value?: number
  /** Solo en mazos: cada vez que pasó al histórico o volvió a usarse, del más reciente al más antiguo. */
  status_log?: StatusChange[]
}

/** Un paso de un mazo al histórico (con las copias que salieron) o su vuelta a usarse. */
export interface StatusChange {
  status: LocationStatus
  at: string
  copies: number
}

/** Copias de un mazo que van (o han ido) a «Sin ubicar» al pasarlo al histórico. */
export interface HistoryCard {
  bandai_id: number
  card_number: string
  name: string
  card_type: string
  image: string
  quantity: number
  fake: boolean
}

export type LocationStatus = 'active' | 'parked'

export interface DeckLeader {
  id: number
  card_number: string
  name: string
  image: string
  awakened: boolean
  colors: string[]
}

/** Respuesta de las operaciones de Mi colección sobre una carta. */
export interface OwnedSummary {
  card_id: number
  quantity: number
  fakes: number
  locations: OwnedLocation[]
}

/** Una impresión de un mismo número (normal, SPR, promo, arte alternativo…). */
export interface CardPrint {
  id: number
  ref: string
  rarity_code: string
  card_set: string
  thumb_url: string
}

export interface CardDetail extends CardSummary {
  /** Su enlace legible: BT20-149 (primera impresión), BT20-149-2… */
  ref: string
  /** Todas las impresiones de su número (vacío si solo hay una). */
  prints: CardPrint[]
  /** Cambios de su precio (el historial empieza el día que se activaron los precios). */
  price_history?: PricePoint[]
  text: string
  back_text: string
  back_power: number | null
  series: string
  color_cost: string
  /** El coste de color en colores sueltos: «(Red)(Red)(Blue)» → ['Red', 'Red', 'Blue']. */
  color_cost_colors: string[]
  combo_energy: number | null
  combo_power: number | null
  z_energy_cost: number | null
  characters: string[]
  special_traits: string[]
  eras: string[]
  notes: string
  keywords: string[]
  keyword_families: string[]
  keyword_mentions: string[]
  timing: string[]
  keyword_rules: string[]
  regulations: string[]
  config: Record<string, string | null>
  back_config: Record<string, string | null>
  /** Errata oficial de la carta (null si no tiene). */
  errata: CardErrataInfo | null
  /** Preguntas y respuestas oficiales (Card Q&A). */
  rulings: CardRuling[]
}

/** Un cambio real detectado al sincronizar (carta nueva, texto, banlist, errata…). */
export interface CardChange {
  id: number
  kind: 'new' | 'text' | 'image' | 'stats' | 'banned' | 'limited' | 'legal' | 'errata' | 'ruling'
  kind_label: string
  created_at: string
  card_id: number | null
  card_number: string
  card_name: string
  thumb_url: string
  field: string
  before: string
  after: string
}

export interface ChangesResponse {
  count: number
  page: number
  pages: number
  kinds: { kind: CardChange['kind']; label: string; count: number }[]
  results: CardChange[]
}

/** Vista previa de restaurar la copia JSON (sustituye la colección). */
export interface RestorePreview {
  exported_at: string | null
  before: { copies: number; cards: number }
  after: { copies: number; cards: number; fakes: number }
  added: number
  removed: number
  create_locations: string[]
  emptied_locations: string[]
  locations: { name: string; before: number; after: number; new: boolean }[]
  changes: { card_id: number; number: string; name: string; location: string; fake: boolean; before: number; after: number }[]
  changes_total: number
  skipped: { card: string; reason: string }[]
}

/** Vista previa de importar Mi colección desde CSV (nunca borra: solo suma copias). */
export interface CsvImportPreview {
  rows: {
    line: number
    card_id: number
    card_number: string
    name: string
    location: string
    unknown_location: string
    qty: number
    fake: boolean
    notes: string
  }[]
  errors: { line: number; reason: string }[]
  ambiguous: { line: number; number: string; qty: number; options: { id: number; card_set: string }[] }[]
  totals: { rows: number; copies: number; fakes: number; unknown_locations: string[]; skipped: number }
}

export interface CardErrataInfo {
  card_name: string
  before: string
  after: string
  notes: string
  image_url: string
  date: string
  list_updated: string
  /** La frase antigua tal como aparece en el texto de esta impresión (null si no está o ya viene corregida). */
  match?: string | null
}

export interface CardRuling {
  order: number
  question: string
  answer: string
  is_new: boolean
  set_label: string
}

export interface SearchResponse {
  count: number
  page: number
  page_size: number
  pages: number
  results: CardSummary[]
  /** Solo en Mi colección */
  total_copies?: number
  /** Solo en Mi colección: valor de las copias auténticas que se ven (con los filtros). */
  value?: CollectionValue
}

/** Estado del panel facetado: valores marcados (OR / AND) o rango numérico por campo. */
export interface FacetSelection {
  values: (string | number)[]
  match: 'any' | 'all'
  min?: number | ''
  max?: number | ''
}

export type FacetState = Record<string, FacetSelection>

export type SkillCategory = 'timing' | 'skill' | 'keyword'

export interface KeywordSkill {
  name: string
  category: SkillCategory
  description: string
  order: number
}

export interface KeywordSkillsResponse {
  updated: string
  source: string
  skills: KeywordSkill[]
  /** 'Over Realm X' -> [{value: 'Over Realm 3', count}, …] */
  variants: Record<string, FacetValue[]>
  /** habilidad normalizada ('Once Per Turn', 'Over Realm 3') -> nombre oficial */
  aliases: Record<string, string>
  deck_rules: Record<string, string>
}


/** Mazos: listas (versiones) y partidas. Las cartas van por su id de Bandai (= CardSummary.id). */
export type DeckSection = 'main' | 'z' | 'side'
export type MatchResult = 'win' | 'loss' | 'draw'

export interface DeckListCard {
  bandai_id: number
  section: DeckSection
  quantity: number
}

export interface DeckChange {
  bandai_id: number
  section: DeckSection
  delta: number
}

export interface MatchRecord {
  played: number
  wins: number
  losses: number
  draws: number
  win_rate: number | null
}

export interface LeaderRecord extends MatchRecord {
  leader_bandai_id: number | null
  leader_name: string
}

export interface DeckVersion {
  id: number
  number: number
  name: string
  notes: string
  /** Guardada sola al anotar la primera partida (con lo que había en la caja). */
  automatic: boolean
  /** La lista principal: la de la caja, con la que se anotan las partidas. */
  principal: boolean
  created_at: string
}

export interface Match {
  id: number
  version: number
  played_on: string
  opponent_leader_bandai_id: number | null
  opponent_leader_name: string
  opponent_name: string
  result: MatchResult
  went_first: boolean | null
  score: string
  event: string
  notes: string
  created_at: string
  /** En la vista del mazo: número de la versión con la que se jugó. */
  version_number?: number
}

export type MatchInput = Omit<Match, 'id' | 'version' | 'created_at' | 'version_number'> & { version?: number }

export interface DeckDetail {
  deck: { id: number; name: string }
  /** Lo que hay en la caja del mazo. */
  current: DeckListCard[]
  /** Id de la lista principal. */
  principal: number | null
  /** Número de la lista con la que se compara la caja (la principal o, si no hay, la última). */
  compared_to: number | null
  /** Lo que hay en la caja frente a esa lista. */
  changes: DeckChange[]
  /** Lo que pide la lista principal y no está en la caja: cartas que no tienes (cuentan en el mazo igualmente). */
  missing: DeckListCard[]
  versions: (DeckVersion & { record: MatchRecord; copies: number })[]
  matches: Match[]
  record: MatchRecord
  by_leader: LeaderRecord[]
  /** Mazo importado: su lista de recogida (cartas por sacar), si aún la tiene. */
  pick_list: { total: number; done: number } | null
  /** Datos de catálogo de todas las cartas que aparecen. */
  catalog: Record<number, CardSummary>
}

/** Vista de archivador: qué hay en cada bolsillo de cada página y lo que está sin colocar. */
export interface BinderData {
  binder: { id: number; uid: string; name: string; rows: number; cols: number }
  pages: number
  /** `count`: copias de esa carta en el bolsillo (una detrás de otra). */
  slots: { page: number; slot: number; bandai_id: number; fake: boolean; count: number }[]
  unplaced: { bandai_id: number; fake: boolean; quantity: number }[]
  copies: number
  /** Copias con bolsillo. */
  placed: number
  /** Copias sueltas de cartas que ya tienen bolsillo (se pueden juntar con ellas). */
  stackable: number
  /** Lo justo de cada carta (de los bolsillos pedidos y, con `tray`, de lo sin colocar). */
  catalog: Record<number, BinderCard>
}
export type BinderCard = Pick<CardSummary, 'id' | 'card_number' | 'name' | 'image_url' | 'thumb_url'>
/** Qué se pide al archivador: los bolsillos de esas páginas y, con `tray`, las cartas de lo sin colocar. */
export interface BinderView {
  pages: number[]
  tray: boolean
}
export type BinderSpot = { page: number; slot: number } | { bandai_id: number; fake: boolean }

/** La lista de recogida guardada de un mazo importado. */
export interface SavedPickList {
  deck: string
  groups: PickGroup[]
  /** Claves «<location_id>-<bandai_id>» de las cartas ya sacadas. */
  done: string[]
  created_at: string
  catalog: Record<number, CardSummary>
}

export interface DeckVersionDetail extends DeckVersion {
  deck: number
  cards: DeckListCard[]
  previous: number | null
  changes: DeckChange[]
  matches: Match[]
  record: MatchRecord
  by_leader: LeaderRecord[]
  catalog: Record<number, CardSummary>
}

/** Hacer principal una versión: qué copias salen del mazo y cuáles entran (y de dónde). */
export interface RestoreSource {
  id: number
  name: string
  kind: LocationKind
  is_default: boolean
  authentic: number
  fakes: number
}

export interface RestorePlan {
  version?: number
  default_target: { id: number; name: string; kind: LocationKind; is_default: boolean }
  outgoing: { bandai_id: number; quantity: number; fakes: number }[]
  incoming: { bandai_id: number; quantity: number; missing: number; sources: RestoreSource[] }[]
  catalog: Record<number, CardSummary>
}

export interface RestoreResult {
  moved_out: number
  moved_in: number
  missing: { bandai_id: number; quantity: number }[]
}

/** Imagen para cuadrículas y listas: la miniatura si la hay, si no la original. */
export const cardThumb = (card: Pick<CardSummary, 'image_url' | 'thumb_url'>): string => card.thumb_url || card.image_url

/** Importar un mazo: una carta de la lista (por número, cualquier impresión). */
export interface DeckImportRow {
  bandai_id: number
  number: string
  name: string
  /** Copias por sección: leader, main, z, side. */
  sections: Partial<Record<'leader' | 'main' | 'z' | 'side', number>>
  quantity: number
  /** Copias que ya están en el mazo destino (al añadir la lista a un mazo que ya tienes). */
  in_deck: number
  /** Copias libres (Sin ubicar, archivadores, cajas). */
  free: number
  /** Copias que están en otros mazos. */
  in_use: { deck_id: number; deck: string; quantity: number }[]
  /** Copias que no tienes ni libres ni en otros mazos (las falsas no cuentan). */
  missing: number
  /** De qué ubicaciones libres salen las copias. */
  from: { location: string; quantity: number }[]
}

/** Dónde coger las copias del mazo importado, por ubicación y en su orden dentro de ella. */
export interface PickGroup {
  location_id: number
  location: string
  /** «out»: copias que hay que sacar del mazo (han pasado a «Sin ubicar»). */
  kind: LocationKind | 'out'
  cards: {
    bandai_id: number
    number: string
    name: string
    rarity: string
    quantity: number
    /** Puesto en «Mi orden» de la ubicación. */
    position: number | null
    /** Líneas de su nota (p. ej. «P. 12 · row 2 · col 3»). */
    notes: string[]
    /** Copias que pide la lista de este sitio (en la comprobación). */
    needed?: number
    /** Archivador: todas las posiciones de esa carta ahí; `notes` son las que se cogen (se pueden elegir). */
    options?: string[]
  }[]
}

export interface DeckImportPreview {
  source: string
  source_label: string
  /** Nombre del mazo en la web de origen (si lo trae). */
  name: string
  /** La lista leída: [número, sección, copias]; se devuelve tal cual al crear el mazo. */
  lines: [string, string, number][]
  rows: DeckImportRow[]
  has_leader: boolean
  /** Mazos en uso que ya tienen este Leader: se puede añadir la lista a uno de ellos en vez de crear otro. */
  existing_decks: { id: number; name: string }[]
  /** Mazo al que se añadiría la lista (null: mazo nuevo). */
  target: { id: number; name: string } | null
  totals: { cards: number; in_deck: number; free: number; in_use: number; missing: number; leaving: number }
  /** Copias del mazo destino que no están en la lista nueva: salen a «Sin ubicar». */
  leaving: { bandai_id: number; number: string; name: string; quantity: number; fake: boolean }[]
  /** Dónde coger las copias, por sitio y en su orden (libres primero; luego los mazos, que solo cuentan si se marcan). */
  by_location: PickGroup[]
  /** Mazos que tienen cartas de la lista: cuáles y cuántas. */
  in_use: { deck_id: number; deck: string; copies: number; cards: { bandai_id: number; number: string; name: string; quantity: number }[] }[]
  /** Números que no están en el catálogo. */
  unknown: string[]
  /** Líneas del texto que no se entendieron. */
  unread: string[]
  catalog: Record<number, CardSummary>
}

export interface DeckImportResult {
  deck: { id: number; uid: string; name: string }
  /** false: la lista se ha añadido como versión nueva de un mazo que ya tenías. */
  created: boolean
  version: number
  moved: number
  /** Copias que han salido del mazo a «Sin ubicar». */
  removed: number
  /** Copias de más (posiciones elegidas por encima de lo que pide la lista), que también entran en el mazo. */
  extra: number
  missing: number
  unknown: string[]
  decks_changed: { deck_id: number; deck: string; copies: number; version: number }[]
  pick_list: PickGroup[]
  catalog: Record<number, CardSummary>
}

/** Líneas de nota iguales juntas: «P. 7 · row 1 · col 1 ×2» (varias copias en el mismo bolsillo). */
export function groupNotes(lines: string[]): string[] {
  const counts = new Map<string, number>()
  for (const l of lines) counts.set(l, (counts.get(l) ?? 0) + 1)
  return [...counts].map(([l, n]) => (n > 1 ? `${l} ×${n}` : l))
}

/** Mis wants (cartas que quiero comprar), con lo que ya tengo de cada una y su precio aproximado. */
export interface WantsData {
  wants: {
    bandai_id: number
    quantity: number
    added_at: string
    /** Copias auténticas que ya tengo de esta impresión. */
    owned: number
    /** Y de otras impresiones de la misma carta. */
    owned_other_prints: number
    /** Precio aproximado × copias (null sin precio). */
    cost: number | null
  }[]
  copies: number
  cost: number
  without_price: number
  catalog: Record<number, CardSummary>
}

/** Página Tools: comprobaciones de /api/health/, sincronizaciones con Bandai y últimos errores. */
export interface HealthCheck {
  key: string
  label: string
  kind: 'critical' | 'warning' | 'optional'
  ok: boolean | null
  detail: string
}
export interface SyncRunRow {
  id: number
  started_at: string
  finished_at: string | null
  status: 'running' | 'success' | 'partial' | 'failed'
  full: boolean
  listed: number
  fetched: number
  created: number
  updated: number
  failed: number
  error: string
}
export interface ErrorEntry {
  id: number
  source: 'server' | 'worker' | 'web'
  source_label: string
  kind: string
  message: string
  where: string
  traceback: string
  request: string
  count: number
  first_seen: string
  last_seen: string
  resolved_at: string | null
}

/** Histórico de cambios (Tools → History): una acción y lo que cambió. */
export interface HistoryActivity {
  id: number
  kind: string
  kind_label: string
  title: string
  source: 'web' | 'scanner' | 'admin'
  created_at: string
  updated_at: string
  undone_at: string | null
  undo_of: { id: number; title: string } | null
  restore_point: number | null
  /** Cambio deshecho: el «Undo» que hay que deshacer para rehacerlo. */
  redo_id: number | null
  added: number
  removed: number
  moved: number
  cards: number
  locations: string[]
}
export interface HistoryCopyChange {
  location_id: number
  location: string
  fake: boolean
  before: number
  after: number
  notes_before: string
  notes_after: string
}
export interface HistoryDetail extends HistoryActivity {
  copies: { card: { id: number; card_number: string; name: string; image_url?: string; thumb_url?: string }; changes: HistoryCopyChange[] }[]
  other: string[]
}
export interface HistoryPage {
  count: number
  page: number
  pages: number
  results: HistoryActivity[]
  kinds: Record<string, string>
}
export interface HistoryFilter {
  kind?: string
  source?: string
  card?: number
  location?: number
  q?: string
  from?: string
  to?: string
  page?: number
  page_size?: number
}
export interface UndoCheck {
  ok: boolean
  undone: boolean
  conflict_rows: number
  later: { id: number; title: string; updated_at: string }[]
  detail: HistoryDetail
}
export interface RestorePointRow {
  id: number
  created_at: string
  reason: string
  activity: number | null
}

/** Tools → Printings review: versiones de DeckPlanet que quizá no tenemos. */
export type ReviewMark = '' | 'missing' | 'have' | 'ignore'
export interface PrintingReviewGroup {
  number: string
  name: string
  series: string
  kind: 'absent' | 'fewer'
  their_versions: number
  our_versions: number
  theirs: { id: number; code: string; image_url: string; mark: ReviewMark; note: string }[]
  ours: { id: number; card_number: string; name: string; rarity: string; card_set: string; image_url: string; thumb_url: string }[]
}
export interface PrintingReviewPage {
  results: PrintingReviewGroup[]
  count: number
  page: number
  pages: number
  totals: { cards: number; versions: number; pending: number; missing: number; have: number; ignore: number }
  series: string[]
}

/** Locations → Future decks: un mazo que quiero montar (solo la lista) y cuántas cartas tengo. */
export interface PlannedDeck {
  id: number
  name: string
  source: string
  source_label: string
  notes: string
  created_at: string
  updated_at: string
  leader_bandai_id: number | null
  cards: number
  main: number
  z: number
  side: number
  /** Copias libres (Unsorted, archivadores, cajas). */
  free: number
  /** Copias que tienes, pero en otros mazos. */
  in_decks: number
  missing: number
  cost: number
  unknown: string[]
}
export type PlannedDeckDetail = DeckImportPreview & { planned: PlannedDeck }

/** Locations → Decks → Stats. */
export interface StatsRecord {
  played: number
  wins: number
  losses: number
  draws: number
  win_rate: number | null
}
export interface DeckStatsData {
  totals: StatsRecord & {
    streak: { result: 'win' | 'loss' | 'draw' | null; count: number }
    first: { played: number; wins: number }
    second: { played: number; wins: number }
  }
  best_deck: { deck_id: number; name: string; win_rate: number | null; played: number } | null
  toughest: StatsOpponent[]
  decks: (StatsRecord & {
    deck_id: number
    uid: string
    name: string
    status: string
    last5: StatsGame[]
    first: { played: number; wins: number }
    second: { played: number; wins: number }
    last_played: string
    leader: { id: number; card_number: string; name: string; image: string } | null
  })[]
  opponents: StatsOpponent[]
  matchups: Record<string, Record<string, { played: number; wins: number }>>
  weeks: { week: string; played: number; wins: number; decks: StatsDayDeck[] }[]
  days: { day: string; played: number; wins: number; decks: StatsDayDeck[] }[]
  low_sample: number
  catalog: Record<number, CardSummary>
}
export interface StatsGame {
  result: 'win' | 'loss' | 'draw'
  played_on: string
  went_first: boolean | null
  opponent_leader_bandai_id: number | null
  opponent: string
}
export interface StatsDayDeck {
  deck_id: number
  name: string
  wins: number
  losses: number
  draws: number
}
export interface StatsOpponent {
  key: string
  leader_bandai_id: number | null
  name: string
  played: number
  wins: number
  win_rate: number | null
}

// --- Time Chamber Insights ---------------------------------------------------------------------

export type InsightsSource = 'ranked' | 'events'
export type InsightTier = 'S' | 'A' | 'B' | 'C' | 'D'

export interface InsightMyDeck {
  id: number
  uid: string
  name: string
  leader_number: string
  leader_name: string
  leader_thumb: string
  wins: number
  losses: number
  draws: number
  matches: number
  win_rate: number | null
}

export interface InsightBandRow {
  band?: string
  label?: string
  name?: string
  winRate?: number | null
  games?: number
  matches?: number
}

export interface InsightLengthRow {
  bucket?: string
  label?: string
  name?: string
  range?: string
  winRate?: number | null
  games?: number
  matches?: number
}

export interface InsightLeader {
  card_number: string
  bandai_id: number | null
  name: string
  back_name: string
  card_type: string
  colors: string[]
  rarity_code: string
  thumb_url: string
  image_url: string
  owned: number
  want_qty: number
  tier: InsightTier
  matches: number
  players: number
  wins: number
  losses: number
  draws: number
  win_rate: number | null
  share: number
  vs_field: number | null
  field_covered: number
  avg_rating: number | null
  first_games: number
  first_win_rate: number | null
  second_win_rate: number | null
  avg_turns: number | null
  avg_minutes: number | null
  sample_level: string
  by_band: InsightBandRow[]
  by_length: InsightLengthRow[]
  my_deck: InsightMyDeck | null
  // Tournament-specific optional fields
  deck_count?: number
  top_count?: number
  top4_count?: number
  top8_count?: number
  top16_count?: number
  win_count?: number
  top_share?: number | null
  conversion_rate?: number | null
  event_count?: number
  rank?: number
}

export interface InsightStaple {
  card_number: string
  bandai_id: number | null
  name: string
  card_type: string
  colors: string[]
  rarity_code: string
  thumb_url: string
  image_url: string
  owned: number
  want_qty: number
  price: CardPrice | null
  decks: number
  usage: number
  avg_copies: number
  leaders_count: number
  top_leader: string
  top_leader_name: string
  win_rate: number | null
  impact: number | null
}

export type InsightMatchupRow = [string, string, number, number, number, number]

export interface InsightsDataset {
  match_count?: number
  game_count?: number
  player_count?: number
  event_count?: number
  linked_deck_count?: number
  date_from?: string | null
  date_to?: string | null
  avg_turns?: number | null
  avg_minutes?: number | null
  leader_count?: number
}

export interface InsightsResponse {
  empty: boolean
  source: InsightsSource
  season: string
  current_season: string
  seasons: { value: string; label: string }[]
  fetched_at: string | null
  syncing: boolean
  dataset: InsightsDataset | null
  leaders: InsightLeader[]
  matchups: InsightMatchupRow[]
  cards: InsightStaple[]
  my_decks: InsightMyDeck[]
}

export interface InsightDeckCard {
  card_number: string
  bandai_id: number | null
  name: string
  card_type: string
  colors: string[]
  rarity_code: string
  thumb_url: string
  image_url: string
  owned: number
  want_qty: number
  price: CardPrice | null
  decks: number
  usage: number
  avg_copies: number
  win_rate: number | null
  wr_delta: number | null
}

export interface InsightLeaderMatchup {
  opponent: string
  opponent_name: string
  opponent_colors: string[]
  opponent_thumb: string
  matches: number
  wins: number
  losses: number
  draws: number
  win_rate: number | null
}

export interface InsightLeaderDetail {
  leader: InsightLeader
  matchups: InsightLeaderMatchup[]
  deck_cards: {
    main: InsightDeckCard[]
    z: InsightDeckCard[]
    sided_in: InsightDeckCard[]
    sided_out: InsightDeckCard[]
  }
  source: InsightsSource
  season: string
  fetched_at: string | null
}

export interface InsightsSyncRun {
  id: number
  started_at: string
  finished_at: string | null
  status: 'running' | 'success' | 'partial' | 'failed'
  ranked_leaders: number
  event_archetypes: number
  error: string
}
