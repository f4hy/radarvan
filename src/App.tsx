import { ThemeProvider } from "@mui/material/styles"
import { QueryClientProvider } from "@tanstack/react-query"
import {
  BrowserRouter,
  Navigate,
  Route,
  Routes,
  useSearchParams,
} from "react-router"
import "./App.css"
import { AuthProvider } from "./lib/AuthContext"
import ErrorBoundary from "./components/ErrorBoundary"
import Menu from "./Menu"
import { PlayerColorsProvider } from "./lib/PlayerColorsContext"
import NotFound from "./components/NotFound"
import { queryClient } from "./lib/queryClient"
import {
  DEFAULT_ROUTE,
  LEGACY_PAGE_PARAM,
  RETIRED_SLUGS,
  ROUTES,
  routeBySlug,
} from "./routes"
import theme from "./lib/theme"

// Preserves whatever preference was stored under the pre-MUI-cssVariables
// color mode context, so migrating doesn't reset anyone's saved theme.
const MODE_STORAGE_KEY = "radarvan-color-mode"

/**
 * The app routed on `?page=<slug>` before it had a router, and those links were
 * built to be pasted into chat — so they exist, in Discord scrollback, forever.
 * This translates one into its path form, carrying the rest of the query string
 * (`date`, `player`, `player1`/`player2`) across untouched.
 *
 * `replace` so the legacy URL doesn't sit in history as a step to go Back to.
 * An unknown `?page=` value falls through to the default page rather than the
 * not-found screen: it is more likely a slug this app renamed than a typo, and
 * the visitor came from a link somebody else wrote.
 */
function LegacyPageRedirect() {
  const [params] = useSearchParams()
  const page = params.get(LEGACY_PAGE_PARAM)
  if (page === null) {
    return <Navigate to={`/${DEFAULT_ROUTE.slug}`} replace />
  }
  const target = routeBySlug(page) ?? DEFAULT_ROUTE
  const rest = new URLSearchParams(params)
  rest.delete(LEGACY_PAGE_PARAM)
  const query = rest.toString()
  return <Navigate to={`/${target.slug}${query ? `?${query}` : ""}`} replace />
}

// The root boundary can't assume the theme or the router mounted, so its
// fallback is plain DOM rather than MUI components.
function RootFallback(error: Error) {
  return (
    <div style={{ padding: 24, fontFamily: "system-ui, sans-serif" }}>
      <h1 style={{ fontSize: 20 }}>Radarvan failed to start</h1>
      <p>Reloading the page usually clears this.</p>
      <pre style={{ whiteSpace: "pre-wrap", color: "#5b6675" }}>
        {error.message}
      </pre>
    </div>
  )
}

export default function App() {
  return (
    <div className="App">
      <ErrorBoundary fallback={RootFallback}>
        <ThemeProvider theme={theme} modeStorageKey={MODE_STORAGE_KEY} noSsr>
          <QueryClientProvider client={queryClient}>
            <BrowserRouter>
              <AuthProvider>
                <PlayerColorsProvider>
                  <Routes>
                    <Route element={<Menu />}>
                      <Route index element={<LegacyPageRedirect />} />
                      {ROUTES.map((route) => (
                        <Route
                          key={route.slug}
                          path={route.path ?? route.slug}
                          element={<route.Component />}
                        />
                      ))}
                      {Object.entries(RETIRED_SLUGS).map(([old, slug]) => (
                        <Route
                          key={old}
                          path={old}
                          element={<Navigate to={`/${slug}`} replace />}
                        />
                      ))}
                      <Route path="*" element={<NotFound />} />
                    </Route>
                  </Routes>
                </PlayerColorsProvider>
              </AuthProvider>
            </BrowserRouter>
          </QueryClientProvider>
        </ThemeProvider>
      </ErrorBoundary>
    </div>
  )
}
