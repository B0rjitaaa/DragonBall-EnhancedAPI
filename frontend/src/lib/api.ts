import type {
  HealthCheck, SyncRunRow, ErrorEntry, DeckStatsData, PlannedDeck, PlannedDeckDetail, CardSummary, PrintingReviewPage, ReviewMark, HistoryDetail, HistoryFilter, HistoryPage, UndoCheck, RestorePointRow, HistoryActivity,
  BinderData, BinderSpot, BinderView, WantsData, CardDetail, ChangesResponse, DeckImportPreview, DeckImportResult, SavedPickList, HistoryCard, CsvImportPreview, DeckDetail, DeckListCard, DeckVersion, RestorePlan, RestoreResult, DeckVersionDetail, FacetsResponse, FieldDef,
  KeywordSkillsResponse, Location, LocationKind, Match, MatchInput, OwnedSummary, RadarResponse, RestorePreview, SearchResponse,
  InsightsResponse, InsightsSource, InsightLeaderDetail, InsightsSyncRun,
} from './types'

import { csrfToken, reportApiFailure } from './errorReporter'

const BASE = import.meta.env.VITE_API_URL ?? '/api'

/** Descarga directa (enlace) de la copia de seguridad de Mi colección. */
export const COLLECTION_BACKUP_URL = `${BASE}/my-collection/backup/`
/** Descarga directa de Mi colección en CSV (para hojas de cálculo). */
export const COLLECTION_CSV_URL = `${BASE}/my-collection/csv/`

/** Error de la API con su estado HTTP y el cuerpo (p. ej. el 409 de quitar una copia repartida). */
export class ApiError extends Error {
  readonly status: number
  readonly body: unknown

  constructor(message: string, status: number, body: unknown) {
    super(message)
    this.status = status
    this.body = body
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken(), ...(init?.headers ?? {}) },
  })
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    let body: unknown = null
    try {
      body = await res.json()
      detail =
        body && typeof body === 'object' && 'detail' in body
          ? String((body as { detail: unknown }).detail)
          : typeof body === 'object' ? Object.values(body as object).flat().join(' · ') : String(body)
    } catch {
      /* respuesta sin JSON */
    }
    // Fallos del servidor y peticiones rechazadas: al registro de errores (y a Telegram).
    if (res.status >= 500 || res.status === 403) reportApiFailure(init?.method ?? 'GET', path, res.status, detail)
    throw new ApiError(detail, res.status, body)
  }
  return (res.status === 204 ? undefined : res.json()) as Promise<T>
}

const post = (body: unknown) => ({ method: 'POST', body: JSON.stringify(body) })

export interface SearchBody {
  /** Solo estas cartas (p. ej. las de un mazo, para filtrarlas) */
  ids?: number[]
  q?: string
  query?: unknown
  ordering?: string
  page?: number
  page_size?: number
  /** 'collection': solo las cartas de Mi colección */
  scope?: Scope
  /** Con scope 'collection': solo las copias de esa ubicación */
  location?: number | null
  /** Con scope 'collection': solo las cartas con copias falsas */
  fake?: boolean
  /** Con scope 'collection': contar también las copias falsas (por defecto, solo las auténticas) */
  include_fakes?: boolean
}

export type Scope = 'all' | 'collection'

export const api = {
  /** Estado del sistema (200 o 503, con el mismo JSON). */
  health: () =>
    fetch(`${BASE}/health/`).then((r) => r.json() as Promise<{ status: string; checked_at: string; checks: HealthCheck[] }>),
  syncRuns: () => request<{ results: SyncRunRow[] }>('/sync/?page_size=10'),
  /** Lanzar una sincronización con Bandai: solo cartas nuevas o completa (409 si ya hay una en marcha). */
  startSync: (full: boolean) => request<{ task_id: string; full: boolean }>('/sync/', post({ full })),
  /** Histórico de cambios de la colección. */
  history: (f: HistoryFilter = {}, signal?: AbortSignal) => {
    const params = new URLSearchParams()
    for (const [k, v] of Object.entries(f)) if (v !== undefined && v !== '' && v !== null) params.set(k, String(v))
    return request<HistoryPage>(`/history/?${params}`, { signal })
  },
  /** El histórico en CSV, con los mismos filtros que la lista. */
  historyCsvUrl: (f: HistoryFilter = {}) => {
    const params = new URLSearchParams()
    for (const [k, v] of Object.entries(f)) if (v !== undefined && v !== '' && v !== null && k !== 'page') params.set(k, String(v))
    return `${BASE}/history/csv/${params.size ? `?${params}` : ''}`
  },
  historyDetail: (id: number) => request<HistoryDetail>(`/history/${id}/`),
  undoCheck: (id: number) => request<UndoCheck>(`/history/${id}/undo/`),
  undo: (id: number) => request<{ undone: number; activity: HistoryActivity | null }>(`/history/${id}/undo/`, { method: 'POST' }),
  restorePoints: () => request<{ results: RestorePointRow[]; days: number }>('/history/restore-points/'),
  restorePointPreview: (id: number) =>
    request<{ id: number; reason: string; created_at: string; changes: number; cards: number; added: number; removed: number }>(`/history/restore-points/${id}/`),
  restoreToPoint: (id: number) => request<{ activity: HistoryActivity | null }>(`/history/restore-points/${id}/`, { method: 'POST' }),
  printingReview: (f: { series?: string; kind?: string; mark?: string; q?: string; page?: number }, signal?: AbortSignal) => {
    const params = new URLSearchParams()
    for (const [k, v] of Object.entries(f)) if (v !== undefined && v !== '') params.set(k, String(v))
    return request<PrintingReviewPage>(`/printing-review/?${params}`, { signal })
  },
  markPrinting: (id: number, mark: ReviewMark) => request<{ id: number; mark: ReviewMark }>(`/printing-review/${id}/`, post({ mark })),
  /** Locations → Future decks. */
  plannedDecks: () => request<{ results: PlannedDeck[]; catalog: Record<number, CardSummary> }>('/my-collection/planned-decks/'),
  createPlannedDeck: (body: { source?: string; lines?: DeckImportPreview['lines']; name?: string }) =>
    request<PlannedDeck>('/my-collection/planned-decks/', post(body)),
  plannedDeck: (id: number) => request<PlannedDeckDetail>(`/my-collection/planned-decks/${id}/`),
  updatePlannedDeck: (id: number, body: { name?: string; notes?: string; source?: string }) =>
    request<PlannedDeck>(`/my-collection/planned-decks/${id}/`, { method: 'PATCH', body: JSON.stringify(body) }),
  deletePlannedDeck: (id: number) => request<void>(`/my-collection/planned-decks/${id}/`, { method: 'DELETE' }),
  deckStats: (days: number | null, archived: boolean, decks: number[] = [], signal?: AbortSignal) =>
    request<DeckStatsData>(
      `/my-collection/deck-stats/?${days ? `days=${days}&` : ''}${archived ? 'archived=1&' : ''}${decks.length ? `decks=${decks.join(',')}` : ''}`,
      { signal },
    ),
  recentErrors: () => request<{ errors: ErrorEntry[]; open: number }>('/errors/'),
  fields: () => request<FieldDef[]>('/fields/'),
  facets: (scope: Scope = 'all', location: number | null = null, includeFakes = false) =>
    request<FacetsResponse>(
      scope === 'collection'
        ? `/facets/?scope=collection${location ? `&location=${location}` : ''}${includeFakes ? '&include_fakes=true' : ''}`
        : '/facets/',
    ),
  facetsFor: (body: SearchBody & { only?: string[] }, signal?: AbortSignal) =>
    request<FacetsResponse>('/facets/', { method: 'POST', body: JSON.stringify(body), signal }),
  search: (body: SearchBody, signal?: AbortSignal) =>
    request<SearchResponse>('/cards/search/', { method: 'POST', body: JSON.stringify(body), signal }),
  card: (id: number) => request<CardDetail>(`/cards/${id}/`),
  keywordSkills: () => request<KeywordSkillsResponse>('/keyword-skills/'),
  /** Novedades: cambios reales detectados en los syncs. */
  changes: (kinds: string[] = [], page = 1) =>
    request<ChangesResponse>(`/changes/?page=${page}${kinds.length ? `&kind=${kinds.join(',')}` : ''}`),
  changesCount: (since: string | null) =>
    request<{ count: number; latest: string | null }>(`/changes/count/${since ? `?since=${encodeURIComponent(since)}` : ''}`),
  /** Mi colección: suma (delta > 0) o resta copias; sin `location`, + va a "Sin ubicar". */
  /** Mi colección: suma (delta > 0) o resta copias; sin `location`, + va a "Sin ubicar". `fake`: restar solo de falsas/auténticas. */
  adjustCollection: (cardId: number, delta: number, location?: number | null, fake?: boolean) =>
    request<OwnedSummary>(
      '/my-collection/adjust/',
      post({ card_id: cardId, delta, ...(location ? { location } : {}), ...(fake != null ? { fake } : {}) }),
    ),
  /** Mueve copias; misma ubicación y `targetFake` distinto = marcarlas como falsas o auténticas. */
  moveCopies: (
    cardId: number,
    source: number,
    target: number,
    quantity: number,
    sourceFake = false,
    targetFake?: boolean,
    noteLine?: string,
  ) =>
    request<OwnedSummary>(
      '/my-collection/move/',
      post({
        card_id: cardId,
        source,
        target,
        quantity,
        source_fake: sourceFake,
        ...(targetFake != null ? { target_fake: targetFake } : {}),
        ...(noteLine ? { note_line: noteLine } : {}),
      }),
    ),
  setNote: (cardId: number, location: number, notes: string, fake = false) =>
    request<OwnedSummary>('/my-collection/note/', post({ card_id: cardId, location, notes, fake })),
  /** «Mi orden»: esas cartas, en ese orden, dentro de la ubicación. */
  reorderCollection: (location: number, cardIds: number[]) =>
    request<void>('/my-collection/reorder/', post({ location, card_ids: cardIds })),
  /** Importar un CSV: sin `apply`, vista previa; con `apply`, suma las copias reconocidas. */
  previewCsvImport: (csv: string) => request<CsvImportPreview>('/my-collection/import/', post({ csv })),
  applyCsvImport: (csv: string) =>
    request<{ applied: CsvImportPreview['totals'] }>('/my-collection/import/', post({ csv, apply: true })),
  /** Restaurar la copia JSON SUSTITUYENDO la colección: sin `apply`, vista previa; con `apply`, la aplica. */
  previewRestore: (backup: unknown) => request<RestorePreview>('/my-collection/restore/', post({ backup })),
  applyRestore: (backup: unknown) =>
    request<{ applied: { copies: number; rows: number; created_locations: number; skipped: number } }>(
      '/my-collection/restore/', post({ backup, apply: true }),
    ),
  locations: () => request<Location[]>('/my-collection/locations/'),
  /** Wants (cartas que quiero comprar). */
  wantIds: () => request<{ wants: Record<number, number> }>('/my-collection/wants/ids/'),
  wants: () => request<WantsData>('/my-collection/wants/'),
  /** Las wants en PDF (con la búsqueda y el orden de la página). */
  wantsPdfUrl: (q: string, sort: string) => `${BASE}/my-collection/wants/pdf/?${new URLSearchParams({ q, sort })}`,
  setWant: (id: number, quantity: number) =>
    request<{ bandai_id: number; quantity: number }>('/my-collection/wants/', post({ bandai_id: id, quantity })),
  createLocation: (name: string, kind: LocationKind, position = 0, extra: Partial<Pick<Location, 'binder_rows' | 'binder_cols'>> = {}) =>
    request<Location>('/my-collection/locations/', post({ name, kind, position, ...extra })),
  updateLocation: (
    id: number,
    changes: Partial<Pick<Location, 'name' | 'kind' | 'notes' | 'position' | 'binder_rows' | 'binder_cols'>>,
  ) =>
    request<Location>(`/my-collection/locations/${id}/`, { method: 'PATCH', body: JSON.stringify(changes) }),
  /** Mazos al histórico: qué copias saldrían (GET) y pasarlo, con sus copias a «Sin ubicar» (POST). */
  deckHistoryPreview: (id: number) => request<{ deck: string; cards: HistoryCard[] }>(`/my-collection/decks/${id}/to-history/`),
  moveDeckToHistory: (id: number) =>
    request<{ deck: string; target: string; cards: HistoryCard[] }>(`/my-collection/decks/${id}/to-history/`, { method: 'POST' }),
  /** Un mazo del histórico vuelve a usarse; se trae una copia de su líder (null si no tienes ninguna). */
  deckBackInUse: (id: number) =>
    request<{ deck: string; leader: { card_number: string; name: string; from: string; fake: boolean } | null }>(
      `/my-collection/decks/${id}/back-in-use/`, { method: 'POST' }),
  /** El id de una carta a partir de su enlace (BT20-149, BT20-149-2 o el id de Bandai). */
  cardRef: (ref: string) => request<{ id: number; ref: string }>(`/cards/ref/${encodeURIComponent(ref)}/`),
  /** Radar de precios: lo que más sube y baja y lo más caro, en N días. */
  priceRadar: (days: number, scope: 'collection' | 'all') =>
    request<RadarResponse>(`/prices/radar/?days=${days}&scope=${scope}`),
  deleteLocation: (id: number) => request<void>(`/my-collection/locations/${id}/`, { method: 'DELETE' }),
  /** Importar un mazo (enlace de DeckPlanet / Top Deck Diffusion / Time Chamber o lista en texto): qué tienes. */
  previewDeckImport: (source: string) => request<DeckImportPreview>('/my-collection/decks/import/preview/', post({ source })),
  /** La misma vista previa (sin volver a descargar la página) para añadir la lista a `target` o (null) a un mazo nuevo. */
  previewDeckImportFor: (lines: DeckImportPreview['lines'], source: string, name: string, target: number | null) =>
    request<DeckImportPreview>('/my-collection/decks/import/preview/', post({ lines, source, name, target })),
  /** Crear el mazo importado (o añadir la lista a `target`): `lines` de la vista previa y los mazos de los que coger copias. */
  importDeck: (
    lines: DeckImportPreview['lines'], name: string, source: string, takeFrom: number[], target: number | null = null,
    choices: Record<string, string[]> = {},
  ) => request<DeckImportResult>('/my-collection/decks/import/', post({ lines, name, source, take_from: takeFrom, target, choices })),
  /** Lista de recogida de un mazo importado: leerla, guardar lo ya sacado y quitarla. */
  pickList: (deck: number) => request<SavedPickList>(`/my-collection/decks/${deck}/pick-list/`),
  savePicked: (deck: number, done: string[]) =>
    request<SavedPickList>(`/my-collection/decks/${deck}/pick-list/`, { method: 'PATCH', body: JSON.stringify({ done }) }),
  deletePickList: (deck: number) => request<void>(`/my-collection/decks/${deck}/pick-list/`, { method: 'DELETE' }),
  /** Vista de archivador de un Binder: leerla, mover una copia (a otro bolsillo o a «sin colocar») y sus páginas. */
  binder: (id: number, view: BinderView) =>
    request<BinderData>(`/my-collection/binders/${id}/?pages=${view.pages.join(',')}${view.tray ? '&tray=1' : ''}`),
  /** `one`: solo una copia del bolsillo (si no, todas las de ese bolsillo). */
  binderMove: (id: number, source: BinderSpot, target: { page: number; slot: number } | null, one: boolean, view: BinderView) =>
    request<BinderData>(`/my-collection/binders/${id}/move/`, post({ source, target, one, ...view })),
  /** Junta las copias sueltas de cada carta con las que ya tienen bolsillo. */
  binderStack: (id: number, view: BinderView) => request<BinderData>(`/my-collection/binders/${id}/stack/`, post({ ...view })),
  binderPage: (id: number, action: 'insert-page' | 'delete-page' | 'move-page', page: number, to: number | undefined, view: BinderView) =>
    request<BinderData>(`/my-collection/binders/${id}/${action}/`, post({ page, ...(to ? { to } : {}), ...view })),
  /** Mazos: lista actual, versiones guardadas y partidas. */
  deck: (id: number) => request<DeckDetail>(`/my-collection/decks/${id}/`),
  /** Guarda una lista: `cards` (la editada) o, sin ella, lo que hay en la caja. */
  saveDeckVersion: (deck: number, name = '', notes = '', cards?: DeckListCard[]) =>
    request<DeckVersion>(`/my-collection/decks/${deck}/versions/`, post({ name, notes, ...(cards ? { cards } : {}) })),
  /** Copias «missing» del mazo: «have» = las tengo (entran en la colección, en el mazo); «remove» = fuera de la lista. */
  deckMissing: (deck: number, bandai_id: number, section: 'main' | 'side', action: 'have' | 'remove') =>
    request<{ quantity: number }>(`/my-collection/decks/${deck}/missing/`, post({ bandai_id, section, action })),
  /** Qué copias habría que mover para que la caja del mazo tenga esa lista. */
  deckPlan: (deck: number, cards: DeckListCard[]) => request<RestorePlan>(`/my-collection/decks/${deck}/plan/`, post({ cards })),
  deckVersion: (id: number) => request<DeckVersionDetail>(`/my-collection/deck-versions/${id}/`),
  updateDeckVersion: (id: number, changes: Partial<Pick<DeckVersion, 'name' | 'notes'>>) =>
    request<DeckVersion>(`/my-collection/deck-versions/${id}/`, { method: 'PATCH', body: JSON.stringify(changes) }),
  deleteDeckVersion: (id: number) => request<void>(`/my-collection/deck-versions/${id}/`, { method: 'DELETE' }),
  /** Hacer principal una versión: el plan de movimientos y ejecutarlo (las copias se mueven de verdad). */
  restorePlan: (id: number) => request<RestorePlan>(`/my-collection/deck-versions/${id}/restore/`),
  restoreVersion: (
    id: number,
    body: { default_target: number; targets: Record<number, number>; sources: Record<number, number> },
  ) => request<RestoreResult>(`/my-collection/deck-versions/${id}/restore/`, post(body)),
  /** Sin `version`: con la lista actual (si cambió desde la última versión, se guarda una nueva). */
  addMatch: (deck: number, match: MatchInput) => request<Match>(`/my-collection/decks/${deck}/matches/`, post(match)),
  updateMatch: (id: number, changes: Partial<MatchInput>) =>
    request<Match>(`/my-collection/matches/${id}/`, { method: 'PATCH', body: JSON.stringify(changes) }),
  deleteMatch: (id: number) => request<void>(`/my-collection/matches/${id}/`, { method: 'DELETE' }),
  /** Copias de esa carta del mazo que van al side deck. */
  setSide: (deck: number, cardId: number, quantity: number) =>
    request<{ bandai_id: number; side: number }>(`/my-collection/decks/${deck}/side/`, post({ bandai_id: cardId, quantity })),
  /** Time Chamber meta insights (Ranked Ladder & Tournaments). */
  insights: (source: InsightsSource = 'ranked', season = '') => {
    const p = new URLSearchParams({ source })
    if (season) p.set('season', season)
    return request<InsightsResponse>(`/insights/?${p.toString()}`)
  },
  insightLeader: (cardNumber: string, source: InsightsSource = 'ranked', season = '') => {
    const p = new URLSearchParams({ source })
    if (season) p.set('season', season)
    return request<InsightLeaderDetail>(`/insights/leader/${encodeURIComponent(cardNumber)}/?${p.toString()}`)
  },
  insightsSyncRuns: () => request<{ syncing: boolean; runs: InsightsSyncRun[] }>('/insights/sync/'),
  startInsightsSync: () => request<{ task_id: string; queued: boolean }>('/insights/sync/', { method: 'POST' }),
  savePlannedDeckFromLines: (name: string, lines: [string, string, number][], notes = '') =>
    request<PlannedDeck>('/my-collection/planned-decks/', post({ name, source: 'time-chamber', lines, notes })),
}
