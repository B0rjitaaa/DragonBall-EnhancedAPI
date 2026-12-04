import { StrictMode, Suspense, lazy } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import LocationsPage from './LocationsPage.tsx'
import BinderPage from './BinderPage.tsx'
import NewsPage from './NewsPage.tsx'
import PricesPage from './PricesPage.tsx'
import InsightsPage from './InsightsPage.tsx'
import WantsPage from './WantsPage.tsx'
import ToolsPage from './ToolsPage.tsx'
import HistoryPage from './HistoryPage.tsx'
import PrintingReviewPage from './PrintingReviewPage.tsx'
import NotFoundPage from './NotFoundPage.tsx'
import HealthBanner from './components/HealthBanner.tsx'
import SiteNav from './components/SiteNav.tsx'
import { installErrorReporter } from './lib/errorReporter.ts'
import { currentPage, upgradeLegacyUrl } from './lib/routes.ts'

// Dos páginas con el mismo buscador: todo el catálogo (/) y Mi colección
// (/collection, solo tus cartas; /collection/deck/<uid> dentro de un mazo),
// más la de ubicaciones de Mi colección (/locations) y el escáner (/scan).
installErrorReporter()
upgradeLegacyUrl()
// El escáner (cámara, React Query…) solo se descarga al abrir /scan.
const ScanPage = lazy(() => import('./scan/ScanPage.tsx'))
// La wiki (Markdown y su intérprete) solo se descarga al abrir /wiki.
const WikiPage = lazy(() => import('./WikiPage.tsx'))
const page = currentPage()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <SiteNav active={page === 'binder' ? 'locations' : page === 'history' || page === 'printings' ? 'tools' : page} />
    <HealthBanner />
    {page === 'locations' ? (
      <LocationsPage />
    ) : page === 'binder' ? (
      <BinderPage />
    ) : page === 'news' ? (
      <NewsPage />
    ) : page === 'prices' ? (
      <PricesPage />
    ) : page === 'insights' ? (
      <InsightsPage />
    ) : page === 'wants' ? (
      <WantsPage />
    ) : page === 'tools' ? (
      <ToolsPage />
    ) : page === 'history' ? (
      <HistoryPage />
    ) : page === 'printings' ? (
      <PrintingReviewPage />
    ) : page === 'wiki' ? (
      <Suspense fallback={<p className="muted" style={{ padding: '1rem' }}>Loading the wiki…</p>}>
        <WikiPage />
      </Suspense>
    ) : page === 'notfound' ? (
      <NotFoundPage />
    ) : page === 'scan' ? (
      <Suspense fallback={<p className="muted" style={{ padding: '1rem' }}>Loading the scanner…</p>}>
        <ScanPage />
      </Suspense>
    ) : (
      <App scope={page === 'collection' ? 'collection' : 'all'} />
    )}
  </StrictMode>,
)
