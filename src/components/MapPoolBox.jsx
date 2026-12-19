import { useEffect, useRef } from 'react'
import { CalendarDays, ExternalLink, Info, List, X } from 'lucide-react'
import { PoolSummary, TimeChips, summaryOf } from './PoolCard'

// The box over the desktop map: what you get for clicking a pin. It is the
// list card's own summary (PoolSummary, the same component, fed the same pool
// object) with the pool's other times — nothing here is fetched or computed
// again, and there is no second definition of how a pool is summarised.
//
// Not a modal: the map and the list stay usable behind it. Focus moves into
// it when it opens and goes back to the pin when it closes (button or Esc).
// It says nothing the pool's card doesn't already say on the same page, so
// the no-JS fallback needs no counterpart.
export default function MapPoolBox({ pool, href, emptyLabel, onClose, onShowInList }) {
  const boxRef = useRef(null)
  const { lead, others, isClosed } = summaryOf(pool)
  const headingId = 'map-box-title'

  useEffect(() => {
    const opener = document.activeElement
    boxRef.current?.focus()
    const onKey = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      // Back to the pin that opened it, if it is still on the map.
      if (opener instanceof Element && opener.isConnected) opener.focus?.()
    }
    // Re-run when another pin swaps the pool, so focus follows.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pool.pool_name])

  return (
    <div
      ref={boxRef}
      role="dialog"
      aria-labelledby={headingId}
      tabIndex={-1}
      className="absolute left-3 right-3 top-12 z-10 max-w-md rounded-2xl bg-white shadow-lg ring-1 ring-line focus:outline-none focus-visible:ring-2 focus-visible:ring-tile-blue"
    >
      <div className="flex items-stretch gap-3 p-4 pr-12">
        {/* On the map the activity is always named: a bare "6:30" needs it. */}
        <PoolSummary pool={pool} showSessionType headingId={headingId} />
      </div>
      <button
        type="button"
        onClick={onClose}
        aria-label={`Close ${pool.pool_name}`}
        className="absolute right-2 top-2 rounded-full p-1.5 text-muted hover:bg-deck hover:text-deep-end focus:outline-none focus-visible:ring-2 focus-visible:ring-tile-blue"
      >
        <X size={18} aria-hidden="true" />
      </button>
      {/* Chips only when the pool has a session under the current filters:
          without one, its week of every activity would read as today's. */}
      {lead && others.length > 0 && (
        <div className="-mt-1 px-4 pb-3">
          <TimeChips schedules={others} />
        </div>
      )}
      {!lead && !isClosed && emptyLabel && (
        <p className="-mt-1 px-4 pb-3 text-sm text-muted">{emptyLabel}</p>
      )}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line/60 px-4 py-2.5 text-sm">
        {/* Only for a pool that has a card in the list right now — the map
            shows every pool in the city, the list only the chosen borough. */}
        {onShowInList && (
          <button
            type="button"
            onClick={onShowInList}
            className="inline-flex items-center gap-1.5 font-medium text-tile-blue hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-tile-blue"
          >
            {pool.notes ? <Info size={15} aria-hidden="true" /> : <List size={15} aria-hidden="true" />}
            {pool.notes ? 'Notice & details in list' : 'Details in list'}
          </button>
        )}
        {href && (
          // A new tab, so the map and this box stay where they are: the pool's
          // page has no map, and following the link in place lost it. The
          // arrow and the hidden text say so (WCAG G201).
          <a
            href={href}
            target="_blank"
            rel="noopener"
            className="inline-flex items-center gap-1.5 font-medium text-tile-blue hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-tile-blue"
          >
            <CalendarDays size={15} aria-hidden="true" />
            Full schedule &amp; directions
            <ExternalLink size={13} aria-hidden="true" />
            <span className="sr-only">(opens in a new tab)</span>
          </a>
        )}
      </div>
    </div>
  )
}
