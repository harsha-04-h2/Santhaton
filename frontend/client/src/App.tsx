import { lazy, Suspense, useEffect } from "react";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Route, Switch, useLocation } from "wouter";
import { MotionConfig } from "framer-motion";
import ErrorBoundary from "./components/ErrorBoundary";
import { ThemeProvider } from "./contexts/ThemeContext";
import { Header } from "./components/VeritasShell";
import HistorySidebar from "./components/HistorySidebar";
import Home from "./pages/Home";
import NotFound from "./pages/NotFound";

const History = lazy(() => import("./pages/History"));
const ModelLab = lazy(() => import("./pages/ModelLab"));
const About = lazy(() => import("./pages/About"));

function Router() {
  const [location] = useLocation();
  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [location]);
  return (
    <div className="app-layout">
      <HistorySidebar />
      <div className="app-main">
        <Header />
        <Suspense
          fallback={
            <div className="empty-state">
              <p>One moment of clarity…</p>
            </div>
          }
        >
          <Switch>
            <Route path="/" component={Home} />
            <Route path="/history" component={History} />
            <Route path="/models" component={ModelLab} />
            <Route path="/about" component={About} />
            <Route path="/404" component={NotFound} />
            <Route component={NotFound} />
          </Switch>
        </Suspense>
      </div>
    </div>
  );
}
export default function App() {
  return (
    <ErrorBoundary>
      <ThemeProvider defaultTheme="light">
        <MotionConfig reducedMotion="user">
          <TooltipProvider>
            <Toaster />
            <Router />
          </TooltipProvider>
        </MotionConfig>
      </ThemeProvider>
    </ErrorBoundary>
  );
}
