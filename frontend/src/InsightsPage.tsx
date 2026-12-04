import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from './lib/api'
import { colorClass } from './lib/colors'
import { formatEur } from './lib/prices'
import { SkillIndex } from './lib/skills'
import type {
  InsightLeader,
  InsightsResponse,
  InsightsSource,
  InsightStaple,
  InsightTier,
} from './lib/types'
import CardModal from './components/CardModal'
import InsightLeaderModal from './components/InsightLeaderModal'

type Tab = 'tierlist' | 'matchups' | 'staples'
type LeaderView = 'tiers' | 'table'
type LeaderSort = 'tier' | 'win_rate' | 'share' | 'matches' | 'vs_field' | 'first_win_rate' | 'avg_rating'
type StapleFilter = 'usage' | 'impact' | 'missing'

const TIERS: InsightTier[] = ['S', 'A', 'B', 'C', 'D']
const TIER_RANK: Record<InsightTier, number> = { S: 0, A: 1, B: 2, C: 3, D: 4 }
const COLORS = ['Red', 'Blue', 'Green', 'Yellow', 'Black']

const pct = (v: number | null | undefined, d = 1) => (v == null ? '—' : `${(v * 100).toFixed(d)}%`)
const pctInt = (v: number | null | undefined) => (v == null ? '—' : `${Math.round(v * 100)}%`)

function relativeTime(iso: string | null): string {
  if (!iso) return 'Never synced'
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000))
  if (mins < 1) return 'Updated just now'
  if (mins < 60) return `Updated ${mins} min ago`
  const hrs = Math.round(mins / 60)
  if (hrs < 48) return `Updated ${hrs} h ago`
  return `Updated ${Math.round(hrs / 24)} d ago`
}

function wrClass(wr: number | null | undefined): string {
  if (wr == null) return ''
  if (wr >= 0.55) return 'ins-good'
  if (wr <= 0.45) return 'ins-bad'
  return ''
}

export default function InsightsPage() {
  const [source, setSource] = useState<InsightsSource>('ranked')
  const [season, setSeason] = useState('')
  const [data, setData] = useState<InsightsResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [syncing, setSyncing] = useState(false)
  const [syncNotice, setSyncNotice] = useState('')

  const [tab, setTab] = useState<Tab>('tierlist')
  const [leaderView, setLeaderView] = useState<LeaderView>('tiers')
  const [search, setSearch] = useState('')
  const [colorFilter, setColorFilter] = useState('')
  const [tierFilter, setTierFilter] = useState('')
  const [minMatches, setMinMatches] = useState(0)
  const [onlyOwned, setOnlyOwned] = useState(false)
  const [sortBy, setSortBy] = useState<LeaderSort>('tier')

  // Matchups tab state
  const [selectedMatchupLeader, setSelectedMatchupLeader] = useState('')
  const [matrixMode, setMatrixMode] = useState(false)

  // Staples tab state
  const [stapleSearch, setStapleSearch] = useState('')
  const [stapleFilter, setStapleFilter] = useState<StapleFilter>('usage')
  const [wantOverrides, setWantOverrides] = useState<Record<number, number>>({})

  // Modals
  const [openLeader, setOpenLeader] = useState<string | null>(null)
  const [openCardId, setOpenCardId] = useState<number | null>(null)
  const [skills, setSkills] = useState<SkillIndex>(() => SkillIndex.empty())

  useEffect(() => {
    api
      .keywordSkills()
      .then((r) => setSkills(new SkillIndex(r)))
      .catch(() => {})
  }, [])

  const load = useCallback((src: InsightsSource, seas: string) => {
    setLoading(true)
    setError('')
    api
      .insights(src, seas)
      .then((res) => {
        setData(res)
        setSyncing(res.syncing)
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    load(source, season)
  }, [source, season, load])

  // Poll while a sync is running and refresh automatically when finished.
  useEffect(() => {
    if (!syncing) return
    const timer = window.setInterval(() => {
      api
        .insightsSyncRuns()
        .then((r) => {
          if (!r.syncing) {
            setSyncing(false)
            setSyncNotice('')
            load(source, season)
          }
        })
        .catch(() => {})
    }, 3000)
    return () => window.clearInterval(timer)
  }, [syncing, source, season, load])

  function triggerSync() {
    setSyncNotice('')
    setSyncing(true)
    api
      .startInsightsSync()
      .then(() => setSyncNotice('Syncing from Time Chamber…'))
      .catch((e: Error) => {
        setSyncNotice(e.message)
        if (!e.message.toLowerCase().includes('already')) setSyncing(false)
      })
  }

  function switchSource(next: InsightsSource) {
    if (next === source) return
    setSource(next)
    setSeason('')
    if (next === 'events' && tab !== 'tierlist') setTab('tierlist')
  }

  // Filtered & sorted leaders
  const filteredLeaders = useMemo(() => {
    if (!data) return []
    const q = search.trim().toLowerCase()
    const list = data.leaders.filter((l) => {
      if (q && !l.name.toLowerCase().includes(q) && !l.card_number.toLowerCase().includes(q) && !l.back_name.toLowerCase().includes(q)) {
        return false
      }
      if (colorFilter && !l.colors.some((c) => c.toLowerCase() === colorFilter.toLowerCase())) return false
      if (tierFilter && l.tier !== tierFilter) return false
      if (minMatches > 0 && l.matches < minMatches) return false
      if (onlyOwned && l.owned <= 0) return false
      return true
    })
    return [...list].sort((a, b) => {
      switch (sortBy) {
        case 'win_rate':
          return (b.win_rate ?? -1) - (a.win_rate ?? -1)
        case 'share':
          return (b.share ?? 0) - (a.share ?? 0)
        case 'matches':
          return b.matches - a.matches
        case 'vs_field':
          return (b.vs_field ?? -1) - (a.vs_field ?? -1)
        case 'first_win_rate':
          return (b.first_win_rate ?? -1) - (a.first_win_rate ?? -1)
        case 'avg_rating':
          return (b.avg_rating ?? -1) - (a.avg_rating ?? -1)
        default:
          return TIER_RANK[a.tier] - TIER_RANK[b.tier] || (b.win_rate ?? -1) - (a.win_rate ?? -1) || b.share - a.share
      }
    })
  }, [data, search, colorFilter, tierFilter, minMatches, onlyOwned, sortBy])

  const leadersByTier = useMemo(() => {
    const groups: Record<InsightTier, InsightLeader[]> = { S: [], A: [], B: [], C: [], D: [] }
    for (const l of filteredLeaders) groups[l.tier].push(l)
    return groups
  }, [filteredLeaders])

  const leaderByNumber = useMemo(() => {
    const map = new Map<string, InsightLeader>()
    for (const l of data?.leaders ?? []) map.set(l.card_number.toUpperCase(), l)
    return map
  }, [data])

  // Default selected matchup leader (first active deck or top leader)
  useEffect(() => {
    if (!data || data.empty) return
    if (selectedMatchupLeader && leaderByNumber.has(selectedMatchupLeader)) return
    const myFirst = data.my_decks.find((d) => leaderByNumber.has(d.leader_number))
    setSelectedMatchupLeader(myFirst?.leader_number ?? data.leaders[0]?.card_number ?? '')
  }, [data, leaderByNumber, selectedMatchupLeader])

  // Matchups for the selected leader
  const selectedMatchups = useMemo(() => {
    if (!data || !selectedMatchupLeader) return []
    const key = selectedMatchupLeader.toUpperCase()
    const out: { opponent: string; info?: InsightLeader; matches: number; wins: number; losses: number; draws: number; winRate: number }[] = []
    for (const [la, lb, matches, winsA, lossesA, draws] of data.matchups) {
      const a = la.toUpperCase()
      const b = lb.toUpperCase()
      if (a === key && b !== key) {
        out.push({ opponent: b, info: leaderByNumber.get(b), matches, wins: winsA, losses: lossesA, draws, winRate: matches ? (winsA + 0.5 * draws) / matches : 0 })
      } else if (b === key && a !== key) {
        out.push({ opponent: a, info: leaderByNumber.get(a), matches, wins: lossesA, losses: winsA, draws, winRate: matches ? (lossesA + 0.5 * draws) / matches : 0 })
      }
    }
    return out.sort((a, b) => b.matches - a.matches)
  }, [data, selectedMatchupLeader, leaderByNumber])

  // Compact matrix (top 10 leaders by play share)
  const matrixLeaders = useMemo(() => {
    if (!data) return []
    return [...data.leaders].sort((a, b) => b.share - a.share).slice(0, 10)
  }, [data])

  const matchupLookup = useMemo(() => {
    const map = new Map<string, { wr: number; matches: number }>()
    for (const [la, lb, matches, winsA, lossesA, draws] of data?.matchups ?? []) {
      if (!matches) continue
      const a = la.toUpperCase()
      const b = lb.toUpperCase()
      map.set(`${a}|${b}`, { wr: (winsA + 0.5 * draws) / matches, matches })
      map.set(`${b}|${a}`, { wr: (lossesA + 0.5 * draws) / matches, matches })
    }
    return map
  }, [data])

  // Filtered staples
  const filteredStaples = useMemo(() => {
    if (!data) return []
    const q = stapleSearch.trim().toLowerCase()
    const list = data.cards.filter((c) => {
      if (q && !c.name.toLowerCase().includes(q) && !c.card_number.toLowerCase().includes(q)) return false
      if (stapleFilter === 'missing' && c.owned >= Math.max(1, Math.round(c.avg_copies || 1))) return false
      return true
    })
    return [...list].sort((a, b) => {
      if (stapleFilter === 'impact') return (b.impact ?? -9) - (a.impact ?? -9)
      return b.usage - a.usage
    })
  }, [data, stapleSearch, stapleFilter])

  function toggleStapleWant(card: InsightStaple, e: React.MouseEvent) {
    e.stopPropagation()
    if (!card.bandai_id) return
    const cur = wantOverrides[card.bandai_id] ?? card.want_qty
    const next = cur > 0 ? 0 : Math.max(1, Math.round(card.avg_copies || 1) - card.owned)
    setWantOverrides((prev) => ({ ...prev, [card.bandai_id!]: next }))
    api
      .setWant(card.bandai_id, next)
      .catch(() => setWantOverrides((prev) => ({ ...prev, [card.bandai_id!]: cur })))
  }

  const topLeader = data?.leaders[0]

  return (
    <main className="insights-page">
      <header className="ins-head">
        <div>
          <h1>📊 Meta Insights</h1>
          <p className="muted small">
            Source: Time Chamber · {relativeTime(data?.fetched_at ?? null)} · auto every 1 h
          </p>
        </div>
        <div className="ins-head-controls">
          <div className="seg" role="group" aria-label="Data source">
            <button type="button" className={source === 'ranked' ? 'active' : ''} onClick={() => switchSource('ranked')}>
              Ranked Ladder
            </button>
            <button type="button" className={source === 'events' ? 'active' : ''} onClick={() => switchSource('events')}>
              Tournaments
            </button>
          </div>
          {data && data.seasons.length > 0 && (
            <select
              className="input ins-season"
              value={season || data.season}
              onChange={(e) => setSeason(e.target.value)}
              aria-label="Season"
            >
              {data.seasons.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          )}
          <button type="button" className="btn primary" disabled={syncing} onClick={triggerSync}>
            {syncing ? '⏳ Syncing…' : '↻ Sync now'}
          </button>
        </div>
      </header>

      {syncNotice && <p className="ins-notice">{syncNotice}</p>}
      {error && <p className="error">{error}</p>}

      {loading && !data && <p className="muted" style={{ padding: '2rem 0' }}>Loading meta insights…</p>}

      {data?.empty && !loading && (
        <section className="tools-card ins-empty">
          <h2>No Time Chamber data synced yet</h2>
          <p className="muted">
            Click “Sync now” to download the latest Ranked Ladder and Tournament snapshots. Once synced, updates run automatically every hour.
          </p>
          <button type="button" className="btn primary" disabled={syncing} onClick={triggerSync}>
            {syncing ? '⏳ Syncing…' : '↻ Sync from Time Chamber'}
          </button>
        </section>
      )}

      {data && !data.empty && (
        <>
          {/* 3 Summary KPIs */}
          <section className="ins-summary-kpis">
            {source === 'ranked' ? (
              <>
                <div className="ins-stat-card">
                  <span className="ins-kpi-lbl">RANKED MATCHES</span>
                  <strong>{(data.dataset?.match_count ?? 0).toLocaleString('en-GB')}</strong>
                  <span className="muted small">
                    {(data.dataset?.player_count ?? 0).toLocaleString('en-GB')} players · {data.dataset?.leader_count ?? 0} leaders
                  </span>
                </div>
                <div className="ins-stat-card">
                  <span className="ins-kpi-lbl">TOP LEADER</span>
                  <strong className="ins-ellipsis">{topLeader ? topLeader.name : '—'}</strong>
                  <span className="muted small">
                    {topLeader ? `${pct(topLeader.win_rate)} WR · ${pct(topLeader.share)} share` : ''}
                  </span>
                </div>
                <div className="ins-stat-card">
                  <span className="ins-kpi-lbl">AVG GAME PACE</span>
                  <strong>{data.dataset?.avg_turns != null ? `${data.dataset.avg_turns.toFixed(1)} turns` : '—'}</strong>
                  <span className="muted small">
                    {data.dataset?.avg_minutes != null ? `~${Math.round(data.dataset.avg_minutes)} min` : ''}
                    {data.season ? ` · Season ${data.season}` : ''}
                  </span>
                </div>
              </>
            ) : (
              <>
                <div className="ins-stat-card">
                  <span className="ins-kpi-lbl">TOURNAMENTS</span>
                  <strong>{(data.dataset?.event_count ?? 0).toLocaleString('en-GB')}</strong>
                  <span className="muted small">
                    {(data.dataset?.player_count ?? 0).toLocaleString('en-GB')} players
                  </span>
                </div>
                <div className="ins-stat-card">
                  <span className="ins-kpi-lbl">LINKED DECKS</span>
                  <strong>{(data.dataset?.linked_deck_count ?? 0).toLocaleString('en-GB')}</strong>
                  <span className="muted small">{data.dataset?.leader_count ?? 0} archetypes</span>
                </div>
                <div className="ins-stat-card">
                  <span className="ins-kpi-lbl">TOP ARCHETYPE</span>
                  <strong className="ins-ellipsis">{topLeader ? topLeader.name : '—'}</strong>
                  <span className="muted small">
                    {topLeader ? `${pct(topLeader.share)} meta · ${topLeader.win_count ?? 0} wins` : ''}
                  </span>
                </div>
              </>
            )}
          </section>

          {/* Main Tabs */}
          <div className="ins-tabs" role="tablist">
            <button type="button" role="tab" aria-selected={tab === 'tierlist'} className={tab === 'tierlist' ? 'active' : ''} onClick={() => setTab('tierlist')}>
              🏆 Tier List & Decks
            </button>
            {source === 'ranked' && (
              <>
                <button type="button" role="tab" aria-selected={tab === 'matchups'} className={tab === 'matchups' ? 'active' : ''} onClick={() => setTab('matchups')}>
                  ⚔️ Matchups
                </button>
                <button type="button" role="tab" aria-selected={tab === 'staples'} className={tab === 'staples' ? 'active' : ''} onClick={() => setTab('staples')}>
                  🃏 Key Cards ({data.cards.length})
                </button>
              </>
            )}
          </div>

          {/* TAB 1: TIER LIST & DECKS */}
          {tab === 'tierlist' && (
            <section>
              <div className="ins-toolbar">
                <div className="seg">
                  <button type="button" className={leaderView === 'tiers' ? 'active' : ''} onClick={() => setLeaderView('tiers')}>
                    Tier List
                  </button>
                  <button type="button" className={leaderView === 'table' ? 'active' : ''} onClick={() => setLeaderView('table')}>
                    Table
                  </button>
                </div>

                <input
                  type="search"
                  className="input ins-search"
                  placeholder="Search leader or number…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />

                <select className="input" value={colorFilter} onChange={(e) => setColorFilter(e.target.value)} aria-label="Color filter">
                  <option value="">All colors</option>
                  {COLORS.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>

                <select className="input" value={tierFilter} onChange={(e) => setTierFilter(e.target.value)} aria-label="Tier filter">
                  <option value="">All tiers</option>
                  {TIERS.map((t) => (
                    <option key={t} value={t}>Tier {t}</option>
                  ))}
                </select>

                <select className="input" value={minMatches} onChange={(e) => setMinMatches(Number(e.target.value))} aria-label="Minimum matches">
                  <option value={0}>Any sample</option>
                  <option value={10}>10+ {source === 'ranked' ? 'matches' : 'decks'}</option>
                  <option value={25}>25+ {source === 'ranked' ? 'matches' : 'decks'}</option>
                  <option value={50}>50+ {source === 'ranked' ? 'matches' : 'decks'}</option>
                </select>

                <select className="input" value={sortBy} onChange={(e) => setSortBy(e.target.value as LeaderSort)} aria-label="Sort by">
                  <option value="tier">Sort: Tier (S → D)</option>
                  <option value="win_rate">Sort: {source === 'ranked' ? 'Win rate' : 'Conversion'}</option>
                  <option value="share">Sort: Play share</option>
                  <option value="matches">Sort: {source === 'ranked' ? 'Matches' : 'Decks'}</option>
                  {source === 'ranked' && (
                    <>
                      <option value="vs_field">Sort: Vs field</option>
                      <option value="first_win_rate">Sort: Going first</option>
                      <option value="avg_rating">Sort: Pilot rating</option>
                    </>
                  )}
                </select>

                <label className="ins-check">
                  <input type="checkbox" checked={onlyOwned} onChange={(e) => setOnlyOwned(e.target.checked)} />
                  Only Leaders I own
                </label>
              </div>

              <p className="muted small" style={{ marginBottom: '.75rem' }}>
                Showing {filteredLeaders.length} of {data.leaders.length} leaders · click any leader to inspect its decklist, matchups, and missing cards.
              </p>

              {leaderView === 'tiers' ? (
                <div className="ins-tier-board">
                  {TIERS.map((t) => {
                    const row = leadersByTier[t]
                    if (tierFilter && tierFilter !== t) return null
                    return (
                      <div key={t} className="ins-tier-row">
                        <div className={`ins-tier-label t-${t}`}>
                          <span>{t}</span>
                          <small>{row.length}</small>
                        </div>
                        <div className="ins-tier-cards">
                          {row.length === 0 ? (
                            <span className="muted small" style={{ padding: '.6rem' }}>No leaders match filters</span>
                          ) : (
                            row.map((l) => (
                              <button
                                key={l.card_number}
                                type="button"
                                className="ins-leader-tile"
                                onClick={() => setOpenLeader(l.card_number)}
                                title={`${l.name} (${l.card_number})`}
                              >
                                <div className="ins-leader-thumb">
                                  {l.thumb_url ? (
                                    <img src={l.thumb_url} alt={l.name} loading="lazy" />
                                  ) : (
                                    <div className="ins-art-fallback">{l.card_number}</div>
                                  )}
                                  {l.my_deck && <span className="ins-my-tag" title={`Active deck: ${l.my_deck.name}`}>★ Deck</span>}
                                  {!l.my_deck && l.owned > 0 && <span className="ins-own-tag">✓ Own</span>}
                                </div>
                                <div className="ins-leader-info">
                                  <div className="ins-leader-name">{l.name}</div>
                                  <div className="ins-leader-stats">
                                    <span className={wrClass(l.win_rate)}>{pct(l.win_rate)}</span>
                                    <span className="muted">{pct(l.share)}</span>
                                  </div>
                                </div>
                              </button>
                            ))
                          )}
                        </div>
                      </div>
                    )
                  })}
                </div>
              ) : (
                <div className="tools-table-wrap">
                  <table className="tools-table ins-table">
                    <thead>
                      <tr>
                        <th>Tier</th>
                        <th>Leader</th>
                        <th className="num">{source === 'ranked' ? 'Win rate' : 'Conversion'}</th>
                        <th className="num">{source === 'ranked' ? 'Vs field' : 'Top share'}</th>
                        <th className="num">Share</th>
                        <th className="num">{source === 'ranked' ? 'Matches' : 'Decks'}</th>
                        {source === 'ranked' ? (
                          <>
                            <th className="num">1st WR</th>
                            <th className="num">Rating</th>
                          </>
                        ) : (
                          <>
                            <th className="num">Tops</th>
                            <th className="num">Wins</th>
                          </>
                        )}
                        <th>Collection</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredLeaders.map((l) => (
                        <tr key={l.card_number} className="clickable" onClick={() => setOpenLeader(l.card_number)}>
                          <td>
                            <span className={`ins-tier-badge t-${l.tier}`}>{l.tier}</span>
                          </td>
                          <td>
                            <div className="ins-tbl-leader">
                              {l.thumb_url && <img src={l.thumb_url} alt="" className="ins-tbl-thumb" loading="lazy" />}
                              <div>
                                <strong>{l.name}</strong>
                                <div className="muted small">
                                  <span className="dots" style={{ marginRight: 6 }}>
                                    {l.colors.map((c) => (
                                      <i key={c} className={`dot ${colorClass(c)}`} />
                                    ))}
                                  </span>
                                  {l.card_number}
                                </div>
                              </div>
                            </div>
                          </td>
                          <td className={`num ${wrClass(l.win_rate)}`}><strong>{pct(l.win_rate)}</strong></td>
                          <td className={`num ${wrClass(l.vs_field)}`}>{pct(l.vs_field)}</td>
                          <td className="num">{pct(l.share)}</td>
                          <td className="num">{l.matches}</td>
                          {source === 'ranked' ? (
                            <>
                              <td className="num">{pctInt(l.first_win_rate)}</td>
                              <td className="num">{l.avg_rating != null ? Math.round(l.avg_rating) : '—'}</td>
                            </>
                          ) : (
                            <>
                              <td className="num">{l.top_count ?? 0}</td>
                              <td className="num">{l.win_count ?? 0}</td>
                            </>
                          )}
                          <td>
                            {l.my_deck ? (
                              <span className="ins-own-pill ok inline">★ {l.my_deck.name}</span>
                            ) : l.owned > 0 ? (
                              <span className="ins-own-pill ok inline">Owned ×{l.owned}</span>
                            ) : (
                              <span className="muted small">—</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}

          {/* TAB 2: MATCHUPS */}
          {tab === 'matchups' && source === 'ranked' && (
            <section>
              <div className="ins-toolbar">
                <div className="seg">
                  <button type="button" className={!matrixMode ? 'active' : ''} onClick={() => setMatrixMode(false)}>
                    Leader Breakdown
                  </button>
                  <button type="button" className={matrixMode ? 'active' : ''} onClick={() => setMatrixMode(true)}>
                    Top 10 Matrix
                  </button>
                </div>

                {!matrixMode && (
                  <>
                    <select
                      className="input"
                      value={selectedMatchupLeader}
                      onChange={(e) => setSelectedMatchupLeader(e.target.value)}
                      aria-label="Select leader for matchups"
                    >
                      {data.leaders.map((l) => (
                        <option key={l.card_number} value={l.card_number}>
                          [{l.tier}] {l.name} ({l.card_number})
                        </option>
                      ))}
                    </select>
                    {selectedMatchupLeader && (
                      <button type="button" className="btn small" onClick={() => setOpenLeader(selectedMatchupLeader)}>
                        Open decklist →
                      </button>
                    )}
                  </>
                )}
              </div>

              {!matrixMode && data.my_decks.length > 0 && (
                <div className="ins-my-decks-bar">
                  <span className="muted small">Your active decks:</span>
                  {data.my_decks.map((d) => (
                    <button
                      key={d.id}
                      type="button"
                      className={`ins-chip ${selectedMatchupLeader === d.leader_number ? 'active' : ''}`}
                      onClick={() => setSelectedMatchupLeader(d.leader_number)}
                    >
                      ★ {d.name}
                    </button>
                  ))}
                </div>
              )}

              {!matrixMode ? (
                <div className="ins-mu-list" style={{ marginTop: '.75rem' }}>
                  {selectedMatchups.length === 0 ? (
                    <p className="muted">No matchup rows for this leader yet.</p>
                  ) : (
                    selectedMatchups.map((m) => (
                      <button
                        key={m.opponent}
                        type="button"
                        className="ins-mu-row"
                        onClick={() => setOpenLeader(m.opponent)}
                      >
                        <span className="ins-mu-name">
                          <span className="dots">
                            {(m.info?.colors ?? []).map((c) => (
                              <i key={c} className={`dot ${colorClass(c)}`} />
                            ))}
                          </span>
                          {m.info?.name ?? m.opponent}
                          <span className="muted small" style={{ marginLeft: 6 }}>{m.opponent}</span>
                        </span>
                        <div className="ins-bar-track">
                          <div className="ins-bar-mid" />
                          <div
                            className={`ins-bar-fill ${m.winRate >= 0.55 ? 'good' : m.winRate <= 0.45 ? 'bad' : ''}`}
                            style={{ width: `${Math.round(m.winRate * 100)}%` }}
                          />
                        </div>
                        <span className={`ins-bar-val ${wrClass(m.winRate)}`}>{pctInt(m.winRate)}</span>
                        <span className="muted small ins-bar-n">
                          {m.wins}-{m.losses} ({m.matches})
                        </span>
                      </button>
                    ))
                  )}
                </div>
              ) : (
                <div className="tools-table-wrap" style={{ marginTop: '.75rem' }}>
                  <table className="tools-table ins-matrix">
                    <thead>
                      <tr>
                        <th>Leader \ Opp</th>
                        {matrixLeaders.map((l) => (
                          <th key={l.card_number} title={l.name}>
                            <button type="button" className="ins-matrix-hdr" onClick={() => setOpenLeader(l.card_number)}>
                              {l.card_number}
                            </button>
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {matrixLeaders.map((rowL) => (
                        <tr key={rowL.card_number}>
                          <td>
                            <button type="button" className="ins-matrix-row-lbl" onClick={() => setOpenLeader(rowL.card_number)}>
                              <strong>{rowL.name}</strong>
                            </button>
                          </td>
                          {matrixLeaders.map((colL) => {
                            if (rowL.card_number === colL.card_number) {
                              return <td key={colL.card_number} className="ins-cell-self">—</td>
                            }
                            const cell = matchupLookup.get(`${rowL.card_number.toUpperCase()}|${colL.card_number.toUpperCase()}`)
                            if (!cell) return <td key={colL.card_number} className="muted small">·</td>
                            const cls = cell.wr >= 0.55 ? 'cell-good' : cell.wr <= 0.45 ? 'cell-bad' : 'cell-even'
                            return (
                              <td key={colL.card_number} className={cls} title={`${cell.matches} matches`}>
                                {pctInt(cell.wr)}
                              </td>
                            )
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}

          {/* TAB 3: KEY CARDS (STAPLES) */}
          {tab === 'staples' && source === 'ranked' && (
            <section>
              <div className="ins-toolbar">
                <input
                  type="search"
                  className="input ins-search"
                  placeholder="Search staple card or number…"
                  value={stapleSearch}
                  onChange={(e) => setStapleSearch(e.target.value)}
                />
                <div className="seg">
                  <button type="button" className={stapleFilter === 'usage' ? 'active' : ''} onClick={() => setStapleFilter('usage')}>
                    Most played
                  </button>
                  <button type="button" className={stapleFilter === 'impact' ? 'active' : ''} onClick={() => setStapleFilter('impact')}>
                    Highest WR impact
                  </button>
                  <button type="button" className={stapleFilter === 'missing' ? 'active' : ''} onClick={() => setStapleFilter('missing')}>
                    Missing from my collection
                  </button>
                </div>
              </div>

              <div className="ins-staples-grid">
                {filteredStaples.slice(0, 120).map((c) => {
                  const wantQty = c.bandai_id ? (wantOverrides[c.bandai_id] ?? c.want_qty) : 0
                  const need = Math.max(1, Math.round(c.avg_copies || 1))
                  const impactPp = c.impact != null ? c.impact * 100 : null
                  return (
                    <div
                      key={c.card_number}
                      className={`ins-staple-card ${c.bandai_id ? 'clickable' : ''}`}
                      onClick={() => c.bandai_id && setOpenCardId(c.bandai_id)}
                    >
                      <div className="ins-staple-art">
                        {c.thumb_url ? (
                          <img src={c.thumb_url} alt={c.name} loading="lazy" />
                        ) : (
                          <div className="ins-art-fallback">{c.card_number}</div>
                        )}
                      </div>
                      <div className="ins-staple-body">
                        <div className="ins-staple-top">
                          <strong>{c.name}</strong>
                          {c.bandai_id && (
                            <button
                              type="button"
                              className={`ins-want-inline ${wantQty > 0 ? 'on' : ''}`}
                              title={wantQty > 0 ? 'Remove from Wants' : 'Add to Wants'}
                              onClick={(e) => toggleStapleWant(c, e)}
                            >
                              {wantQty > 0 ? '♥' : '♡'}
                            </button>
                          )}
                        </div>
                        <div className="muted small">
                          {c.card_number} · avg ×{c.avg_copies.toFixed(1)} · {c.leaders_count} leaders
                        </div>
                        <div className="ins-staple-metrics">
                          <span><strong>{pct(c.usage)}</strong> decks</span>
                          {impactPp != null && (
                            <span className={`ins-delta ${impactPp >= 0 ? 'pos' : 'neg'}`}>
                              {impactPp >= 0 ? `+${impactPp.toFixed(1)}` : impactPp.toFixed(1)} pp
                            </span>
                          )}
                          {c.price && <span className="ins-price">{formatEur(c.price.eur)}</span>}
                        </div>
                        <div className="ins-staple-foot">
                          {c.owned >= need ? (
                            <span className="ins-own-pill ok inline">✓ Owned ×{c.owned}</span>
                          ) : c.owned > 0 ? (
                            <span className="ins-own-pill partial inline">Owned ×{c.owned}/{need}</span>
                          ) : (
                            <span className="ins-own-pill missing inline">Missing</span>
                          )}
                          {c.top_leader && (
                            <button
                              type="button"
                              className="link small"
                              onClick={(e) => {
                                e.stopPropagation()
                                setOpenLeader(c.top_leader)
                              }}
                            >
                              Top: {c.top_leader}
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  )
                })}
              </div>
            </section>
          )}
        </>
      )}

      {openLeader && (
        <InsightLeaderModal
          leaderNumber={openLeader}
          source={source}
          season={season}
          onClose={() => setOpenLeader(null)}
          onSelectLeader={(num) => setOpenLeader(num)}
          onOpenCard={(id) => setOpenCardId(id)}
          onWantChanged={(id, qty) => setWantOverrides((prev) => ({ ...prev, [id]: qty }))}
        />
      )}

      {openCardId != null && (
        <CardModal
          id={openCardId}
          skills={skills}
          onClose={() => setOpenCardId(null)}
          onFilter={(field, value) => {
            window.location.href = `/?${new URLSearchParams({ [field]: value }).toString()}`
          }}
        />
      )}
    </main>
  )
}
