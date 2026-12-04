import { useEffect, useMemo, useState } from 'react'
import { api } from '../lib/api'
import { colorClass } from '../lib/colors'
import { formatEur } from '../lib/prices'
import type { InsightDeckCard, InsightLeaderDetail, InsightsSource } from '../lib/types'

interface Props {
  leaderNumber: string
  source: InsightsSource
  season: string
  onClose: () => void
  onSelectLeader: (cardNumber: string) => void
  onOpenCard: (bandaiId: number) => void
  onWantChanged?: (bandaiId: number, qty: number) => void
}

type DeckSection = 'main' | 'z' | 'sided_in' | 'sided_out'

const pct = (v: number | null | undefined, digits = 1) => (v == null ? '—' : `${(v * 100).toFixed(digits)}%`)
const pctInt = (v: number | null | undefined) => (v == null ? '—' : `${Math.round(v * 100)}%`)

function wrClass(wr: number | null | undefined): string {
  if (wr == null) return ''
  if (wr >= 0.55) return 'ins-good'
  if (wr <= 0.45) return 'ins-bad'
  return ''
}

function CopiesPill({ owned, avg }: { owned: number; avg: number }) {
  const need = Math.max(1, Math.round(avg || 1))
  if (owned >= need) return <span className="ins-own-pill ok" title={`You own ${owned}`}>✓ ×{owned}</span>
  if (owned > 0) return <span className="ins-own-pill partial" title={`You own ${owned} of ~${need}`}>×{owned}/{need}</span>
  return <span className="ins-own-pill missing">Missing</span>
}

export default function InsightLeaderModal({
  leaderNumber,
  source,
  season,
  onClose,
  onSelectLeader,
  onOpenCard,
  onWantChanged,
}: Props) {
  const [data, setData] = useState<InsightLeaderDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [section, setSection] = useState<DeckSection>('main')
  const [onlyMissing, setOnlyMissing] = useState(false)
  const [showAllMatchups, setShowAllMatchups] = useState(false)
  const [savingDeck, setSavingDeck] = useState(false)
  const [savedNotice, setSavedNotice] = useState('')
  const [wantOverrides, setWantOverrides] = useState<Record<number, number>>({})

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')
    setSavedNotice('')
    setShowAllMatchups(false)
    setSection('main')
    api
      .insightLeader(leaderNumber, source, season)
      .then((res) => {
        if (!cancelled) setData(res)
      })
      .catch((e: Error) => {
        if (!cancelled) setError(e.message)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [leaderNumber, source, season])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const sectionCards = useMemo(() => {
    if (!data) return []
    const list = data.deck_cards[section] ?? []
    if (!onlyMissing) return list
    return list.filter((c) => c.owned < Math.max(1, Math.round(c.avg_copies || 1)))
  }, [data, section, onlyMissing])

  const coreCards = useMemo(() => sectionCards.filter((c) => c.usage >= 0.75), [sectionCards])
  const flexCards = useMemo(() => sectionCards.filter((c) => c.usage < 0.75), [sectionCards])

  const bestMatchups = useMemo(() => {
    if (!data) return []
    return [...data.matchups].filter((m) => m.matches >= 3 && (m.win_rate ?? 0) >= 0.55).sort((a, b) => (b.win_rate ?? 0) - (a.win_rate ?? 0)).slice(0, 5)
  }, [data])

  const toughMatchups = useMemo(() => {
    if (!data) return []
    return [...data.matchups].filter((m) => m.matches >= 3 && (m.win_rate ?? 1) <= 0.45).sort((a, b) => (a.win_rate ?? 1) - (b.win_rate ?? 1)).slice(0, 5)
  }, [data])

  function toggleWant(card: InsightDeckCard, e: React.MouseEvent) {
    e.stopPropagation()
    if (!card.bandai_id) return
    const current = wantOverrides[card.bandai_id] ?? card.want_qty
    const next = current > 0 ? 0 : Math.max(1, Math.round(card.avg_copies || 1) - card.owned)
    setWantOverrides((prev) => ({ ...prev, [card.bandai_id!]: next }))
    api
      .setWant(card.bandai_id, next)
      .then(() => onWantChanged?.(card.bandai_id!, next))
      .catch(() => setWantOverrides((prev) => ({ ...prev, [card.bandai_id!]: current })))
  }

  async function saveAsFutureDeck() {
    if (!data || savingDeck) return
    setSavingDeck(true)
    setSavedNotice('')
    try {
      const lines: [string, string, number][] = [['main', data.leader.card_number, 1]]
      for (const c of data.deck_cards.main) {
        if (c.usage >= 0.5) lines.push(['main', c.card_number, Math.min(4, Math.max(1, Math.round(c.avg_copies || 1)))])
      }
      for (const c of data.deck_cards.z) {
        if (c.usage >= 0.5) lines.push(['z', c.card_number, Math.min(4, Math.max(1, Math.round(c.avg_copies || 1)))])
      }
      for (const c of data.deck_cards.sided_in) {
        if (c.usage >= 0.5) lines.push(['side', c.card_number, Math.min(4, Math.max(1, Math.round(c.avg_copies || 1)))])
      }
      const deckName = `${data.leader.name.slice(0, 90)} (Meta)`
      await api.savePlannedDeckFromLines(deckName, lines, `Imported from Time Chamber Insights (${data.season || 'current'}).`)
      setSavedNotice('Saved to Locations → Future decks!')
    } catch (e) {
      setSavedNotice((e as Error).message)
    } finally {
      setSavingDeck(false)
    }
  }

  const leader = data?.leader
  const isEvents = source === 'events'
  const firstDiff =
    leader && leader.first_win_rate != null && leader.second_win_rate != null
      ? leader.first_win_rate - leader.second_win_rate
      : null

  const renderCardTile = (c: InsightDeckCard) => {
    const wantQty = c.bandai_id ? (wantOverrides[c.bandai_id] ?? c.want_qty) : 0
    const copiesLabel = c.avg_copies % 1 === 0 ? `×${c.avg_copies.toFixed(0)}` : `×${c.avg_copies.toFixed(1)}`
    const deltaPp = c.wr_delta != null ? c.wr_delta * 100 : null
    return (
      <div
        key={`${c.card_number}-${c.bandai_id ?? 'x'}`}
        className={`ins-deck-card ${c.bandai_id ? 'clickable' : ''}`}
        onClick={() => c.bandai_id && onOpenCard(c.bandai_id)}
        title={`${c.name} (${c.card_number})`}
      >
        <div className="ins-deck-art">
          {c.thumb_url ? (
            <img src={c.thumb_url} alt={c.name} loading="lazy" />
          ) : (
            <div className="ins-art-fallback">{c.card_number}</div>
          )}
          <CopiesPill owned={c.owned} avg={c.avg_copies} />
          <span className="ins-copies-badge">{copiesLabel}</span>
          {c.bandai_id && (
            <button
              type="button"
              className={`ins-want-btn ${wantQty > 0 ? 'on' : ''}`}
              title={wantQty > 0 ? `In Wants (×${wantQty}) — click to remove` : 'Add to Wants'}
              onClick={(e) => toggleWant(c, e)}
            >
              {wantQty > 0 ? '♥' : '♡'}
            </button>
          )}
        </div>
        <div className="ins-deck-meta">
          <span className="ins-usage">{pctInt(c.usage)}</span>
          {deltaPp != null && Math.abs(deltaPp) >= 0.2 && (
            <span className={`ins-delta ${deltaPp > 0 ? 'pos' : 'neg'}`}>
              {deltaPp > 0 ? `+${deltaPp.toFixed(1)}` : deltaPp.toFixed(1)} pp
            </span>
          )}
          {c.price && <span className="ins-price">{formatEur(c.price.eur)}</span>}
        </div>
      </div>
    )
  }

  return (
    <div className="modal-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label="Leader breakdown">
      <div className="ins-modal" onClick={(e) => e.stopPropagation()}>
        <div className="ins-modal-top">
          <h2 className="ins-modal-title">
            {leader ? (leader.back_name || leader.name).toUpperCase() : leaderNumber}
          </h2>
          <div className="ins-modal-actions">
            {data && (data.deck_cards.main.length > 0 || data.deck_cards.z.length > 0) && (
              <button type="button" className="btn small" disabled={savingDeck} onClick={saveAsFutureDeck}>
                {savingDeck ? 'Saving…' : '☆ Save as future deck'}
              </button>
            )}
            <button type="button" className="close-btn" onClick={onClose} aria-label="Close">
              ✕
            </button>
          </div>
        </div>

        {savedNotice && (
          <div className="ins-notice">
            {savedNotice}{' '}
            <a className="link" href="/locations">
              Open Locations →
            </a>
          </div>
        )}

        {loading && <p className="muted" style={{ padding: '2rem', textAlign: 'center' }}>Loading leader breakdown…</p>}
        {error && <p className="error" style={{ padding: '1rem' }}>{error}</p>}

        {!loading && data && leader && (
          <div className="ins-modal-body">
            {/* Hero */}
            <div className="ins-hero">
              <div
                className={`ins-hero-art ${leader.bandai_id ? 'clickable' : ''}`}
                onClick={() => leader.bandai_id && onOpenCard(leader.bandai_id)}
              >
                {leader.thumb_url ? (
                  <img src={leader.thumb_url} alt={leader.name} />
                ) : (
                  <div className="ins-art-fallback">{leader.card_number}</div>
                )}
              </div>
              <div className="ins-hero-main">
                <div className="ins-hero-head">
                  <span className={`ins-tier-badge t-${leader.tier}`}>{leader.tier}</span>
                  <span className="ins-hero-name">
                    {leader.name}
                    {leader.back_name ? ` // ${leader.back_name}` : ''}
                  </span>
                  <span className="dots">
                    {leader.colors.map((c) => (
                      <i key={c} className={`dot ${colorClass(c)}`} title={c} />
                    ))}
                  </span>
                  <span className="muted small">{leader.card_number}</span>
                  {leader.owned > 0 && <span className="ins-own-pill ok inline">Owned ×{leader.owned}</span>}
                </div>

                <div className="ins-kpi-strip">
                  {isEvents ? (
                    <>
                      <div className="ins-kpi-box">
                        <span className="ins-kpi-lbl">CONVERSION</span>
                        <strong className={wrClass(leader.conversion_rate)}>{pct(leader.conversion_rate)}</strong>
                        <span className="muted small">{leader.top_count ?? 0} tops / {leader.deck_count ?? 0}</span>
                      </div>
                      <div className="ins-kpi-box">
                        <span className="ins-kpi-lbl">TOP SHARE</span>
                        <strong>{pct(leader.top_share)}</strong>
                        <span className="muted small">{pctInt(leader.field_covered)} events</span>
                      </div>
                      <div className="ins-kpi-box">
                        <span className="ins-kpi-lbl">META SHARE</span>
                        <strong>{pct(leader.share)}</strong>
                        <span className="muted small">{leader.deck_count ?? 0} decks</span>
                      </div>
                      <div className="ins-kpi-box">
                        <span className="ins-kpi-lbl">EVENT WINS</span>
                        <strong>{leader.win_count ?? 0}</strong>
                        <span className="muted small">{leader.event_count ?? 0} events</span>
                      </div>
                      <div className="ins-kpi-box">
                        <span className="ins-kpi-lbl">TOP CUTS</span>
                        <strong>{leader.top4_count ?? 0} / {leader.top8_count ?? 0}</strong>
                        <span className="muted small">Top 4 · Top 8</span>
                      </div>
                      <div className="ins-kpi-box">
                        <span className="ins-kpi-lbl">RANK</span>
                        <strong>#{leader.rank || '—'}</strong>
                        <span className="muted small">tournaments</span>
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="ins-kpi-box">
                        <span className="ins-kpi-lbl">WIN RATE</span>
                        <strong className={wrClass(leader.win_rate)}>{pct(leader.win_rate)}</strong>
                        <span className="muted small">
                          {leader.wins} W · {leader.losses} L{leader.draws ? ` · ${leader.draws} D` : ''}
                        </span>
                      </div>
                      <div className="ins-kpi-box">
                        <span className="ins-kpi-lbl">VS FIELD</span>
                        <strong className={wrClass(leader.vs_field)}>{pct(leader.vs_field)}</strong>
                        <span className="muted small">{pctInt(leader.field_covered)} of field covered</span>
                      </div>
                      <div className="ins-kpi-box">
                        <span className="ins-kpi-lbl">PLAY SHARE</span>
                        <strong>{pct(leader.share)}</strong>
                        <span className="muted small">
                          {leader.matches} matches · {leader.players} {leader.players === 1 ? 'player' : 'players'}
                        </span>
                      </div>
                      <div className="ins-kpi-box">
                        <span className="ins-kpi-lbl">GOING FIRST</span>
                        <strong>{pctInt(leader.first_win_rate)}</strong>
                        <span className="muted small">{pctInt(leader.second_win_rate)} going second</span>
                      </div>
                      <div className="ins-kpi-box">
                        <span className="ins-kpi-lbl">AVG GAME</span>
                        <strong>{leader.avg_turns != null ? `${leader.avg_turns.toFixed(1)} turns` : '—'}</strong>
                        <span className="muted small">
                          {leader.avg_minutes != null ? `${Math.round(leader.avg_minutes)} min` : ''}
                        </span>
                      </div>
                      <div className="ins-kpi-box">
                        <span className="ins-kpi-lbl">PILOT RATING</span>
                        <strong>{leader.avg_rating != null ? Math.round(leader.avg_rating) : '—'}</strong>
                        <span className="muted small">average</span>
                      </div>
                    </>
                  )}
                </div>

                <div className="ins-banners">
                  {firstDiff != null && Math.abs(firstDiff) >= 0.02 && (
                    <div className="ins-callout">
                      {firstDiff > 0 ? 'Better going first' : 'Better going second'}:{' '}
                      {pctInt(leader.first_win_rate)} first, {pctInt(leader.second_win_rate)} second.
                    </div>
                  )}
                  {leader.my_deck && (
                    <a className="ins-callout personal" href={`/collection/deck/${leader.my_deck.uid}`}>
                      ★ Your deck “{leader.my_deck.name}”:{' '}
                      {leader.my_deck.matches > 0
                        ? `${pct(leader.my_deck.win_rate)} (${leader.my_deck.wins}-${leader.my_deck.losses})`
                        : 'no matches logged yet'}
                    </a>
                  )}
                </div>
              </div>
            </div>

            {/* Win rate by rank & game length */}
            {(leader.by_band.length > 0 || leader.by_length.length > 0) && (
              <div className="ins-bars-grid">
                {leader.by_band.length > 0 && (
                  <div>
                    <h3 className="ins-sec-title">Win rate by rank</h3>
                    <div className="ins-bars">
                      {leader.by_band.map((b, i) => {
                        const label = b.band || b.label || b.name || `Rank ${i + 1}`
                        const games = b.games ?? b.matches ?? 0
                        const wr = b.winRate ?? null
                        return (
                          <div key={label} className="ins-bar-row">
                            <span className="ins-bar-lbl">{label}</span>
                            <div className="ins-bar-track">
                              <div className="ins-bar-mid" />
                              {wr != null && <div className="ins-bar-fill" style={{ width: `${Math.min(100, Math.round(wr * 100))}%` }} />}
                            </div>
                            <span className="ins-bar-val">{pctInt(wr)}</span>
                            <span className="muted small ins-bar-n">{games} games</span>
                          </div>
                        )
                      })}
                    </div>
                  </div>
                )}
                {leader.by_length.length > 0 && (
                  <div>
                    <h3 className="ins-sec-title">Win rate by game length</h3>
                    <div className="ins-bars">
                      {leader.by_length.map((b, i) => {
                        const label = b.bucket || b.label || b.name || `Bucket ${i + 1}`
                        const games = b.games ?? b.matches ?? 0
                        const wr = b.winRate ?? null
                        return (
                          <div key={label} className="ins-bar-row">
                            <span className="ins-bar-lbl">
                              {label}
                              {b.range ? <span className="muted"> · {b.range}</span> : ''}
                            </span>
                            <div className="ins-bar-track">
                              <div className="ins-bar-mid" />
                              {wr != null && <div className="ins-bar-fill" style={{ width: `${Math.min(100, Math.round(wr * 100))}%` }} />}
                            </div>
                            <span className="ins-bar-val">{pctInt(wr)}</span>
                            <span className="muted small ins-bar-n">{games} games</span>
                          </div>
                        )
                      })}
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Matchups */}
            {data.matchups.length > 0 && (
              <div className="ins-section">
                <div className="ins-sec-head">
                  <h3 className="ins-sec-title">Matchups</h3>
                  <div className="seg">
                    <button
                      type="button"
                      className={!showAllMatchups ? 'active' : ''}
                      onClick={() => setShowAllMatchups(false)}
                    >
                      Best and toughest
                    </button>
                    <button
                      type="button"
                      className={showAllMatchups ? 'active' : ''}
                      onClick={() => setShowAllMatchups(true)}
                    >
                      All {data.matchups.length}
                    </button>
                  </div>
                </div>

                {showAllMatchups ? (
                  <div className="ins-mu-list">
                    {data.matchups.map((m) => (
                      <button
                        key={m.opponent}
                        type="button"
                        className="ins-mu-row"
                        onClick={() => onSelectLeader(m.opponent)}
                      >
                        <span className="ins-mu-name">
                          <span className="dots">
                            {m.opponent_colors.map((c) => (
                              <i key={c} className={`dot ${colorClass(c)}`} />
                            ))}
                          </span>
                          {m.opponent_name}
                        </span>
                        <div className="ins-bar-track">
                          <div className="ins-bar-mid" />
                          {m.win_rate != null && (
                            <div
                              className={`ins-bar-fill ${m.win_rate >= 0.55 ? 'good' : m.win_rate <= 0.45 ? 'bad' : ''}`}
                              style={{ width: `${Math.round(m.win_rate * 100)}%` }}
                            />
                          )}
                        </div>
                        <span className={`ins-bar-val ${wrClass(m.win_rate)}`}>{pctInt(m.win_rate)}</span>
                        <span className="muted small ins-bar-n">
                          {m.wins}-{m.losses}
                        </span>
                      </button>
                    ))}
                  </div>
                ) : (
                  <div className="ins-mu-split">
                    <div>
                      <p className="ins-sub-lbl">BEST AGAINST</p>
                      {bestMatchups.length === 0 ? (
                        <p className="muted small">Not enough sample (3+ matches)</p>
                      ) : (
                        bestMatchups.map((m) => (
                          <button
                            key={m.opponent}
                            type="button"
                            className="ins-mu-row"
                            onClick={() => onSelectLeader(m.opponent)}
                          >
                            <span className="ins-mu-name">
                              <span className="dots">
                                {m.opponent_colors.map((c) => (
                                  <i key={c} className={`dot ${colorClass(c)}`} />
                                ))}
                              </span>
                              {m.opponent_name}
                            </span>
                            <div className="ins-bar-track">
                              <div className="ins-bar-mid" />
                              <div className="ins-bar-fill good" style={{ width: `${Math.round((m.win_rate ?? 0) * 100)}%` }} />
                            </div>
                            <span className="ins-bar-val ins-good">{pctInt(m.win_rate)}</span>
                            <span className="muted small ins-bar-n">{m.wins}-{m.losses}</span>
                          </button>
                        ))
                      )}
                    </div>
                    <div>
                      <p className="ins-sub-lbl">TOUGHEST AGAINST</p>
                      {toughMatchups.length === 0 ? (
                        <p className="muted small">Not enough sample (3+ matches)</p>
                      ) : (
                        toughMatchups.map((m) => (
                          <button
                            key={m.opponent}
                            type="button"
                            className="ins-mu-row"
                            onClick={() => onSelectLeader(m.opponent)}
                          >
                            <span className="ins-mu-name">
                              <span className="dots">
                                {m.opponent_colors.map((c) => (
                                  <i key={c} className={`dot ${colorClass(c)}`} />
                                ))}
                              </span>
                              {m.opponent_name}
                            </span>
                            <div className="ins-bar-track">
                              <div className="ins-bar-mid" />
                              <div className="ins-bar-fill bad" style={{ width: `${Math.round((m.win_rate ?? 0) * 100)}%` }} />
                            </div>
                            <span className="ins-bar-val ins-bad">{pctInt(m.win_rate)}</span>
                            <span className="muted small ins-bar-n">{m.wins}-{m.losses}</span>
                          </button>
                        ))
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Deck cards */}
            <div className="ins-section">
              <div className="ins-sec-head wrap">
                <div>
                  <h3 className="ins-sec-title">Deck cards</h3>
                  <p className="muted small">
                    Share of this leader's decks running each card · colored tag: win rate when played vs this leader's{' '}
                    {pct(leader.win_rate)}
                  </p>
                </div>
                <div className="ins-deck-controls">
                  <label className="ins-check">
                    <input
                      type="checkbox"
                      checked={onlyMissing}
                      onChange={(e) => setOnlyMissing(e.target.checked)}
                    />
                    Only missing
                  </label>
                  <div className="seg">
                    <button type="button" className={section === 'main' ? 'active' : ''} onClick={() => setSection('main')}>
                      Main deck ({data.deck_cards.main.length})
                    </button>
                    <button type="button" className={section === 'z' ? 'active' : ''} onClick={() => setSection('z')}>
                      Z-deck ({data.deck_cards.z.length})
                    </button>
                    <button type="button" className={section === 'sided_in' ? 'active' : ''} onClick={() => setSection('sided_in')}>
                      Sided in ({data.deck_cards.sided_in.length})
                    </button>
                    <button type="button" className={section === 'sided_out' ? 'active' : ''} onClick={() => setSection('sided_out')}>
                      Sided out ({data.deck_cards.sided_out.length})
                    </button>
                  </div>
                </div>
              </div>

              {sectionCards.length === 0 ? (
                <p className="muted small" style={{ padding: '1rem 0' }}>
                  {onlyMissing ? 'You own all copies of these cards!' : 'No card data for this section.'}
                </p>
              ) : (
                <>
                  {coreCards.length > 0 && (
                    <div className="ins-card-group">
                      <p className="ins-sub-lbl">CORE · IN NEARLY EVERY DECK ({coreCards.length})</p>
                      <div className="ins-deck-grid">{coreCards.map(renderCardTile)}</div>
                    </div>
                  )}
                  {flexCards.length > 0 && (
                    <div className="ins-card-group">
                      <p className="ins-sub-lbl">FLEX PICKS ({flexCards.length})</p>
                      <div className="ins-deck-grid">{flexCards.map(renderCardTile)}</div>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
