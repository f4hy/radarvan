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

// The key visitors' browsers already store their preference under.
const MODE_STORAGE_KEY = "radarvan-color-mode"

/**
 * Redirects a `?page=<slug>` link, still common in Discord history, to its
 * path, keeping the rest of the query. `replace` keeps the old URL out of
 * history. An unknown slug goes to the default page, since the visitor followed
 * someone's link.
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
