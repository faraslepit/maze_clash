import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { Navbar } from './components/Navbar';
import { ProtectedRoute } from './components/ProtectedRoute';
import { getHomePathForRole, useAuth } from './state/authContext';
import { WsSessionProvider } from './state/wsSessionContext';
import { AdminView } from './views/AdminView';
import { AuthView } from './views/AuthView';
import { HistoryView } from './views/HistoryView';
import { LeaderboardView } from './views/LeaderboardView';
import { LobbyView } from './views/LobbyView';
import { MatchView } from './views/MatchView';
import { ModerationView } from './views/ModerationView';

function RootRedirect() {
  const { user, isAuthenticated, isInitializing } = useAuth();
  if (isInitializing) {
    return (
      <div className="panel stub-card">
        <p className="view-subtitle">Проверка сессии...</p>
      </div>
    );
  }
  if (!isAuthenticated || !user) {
    return <Navigate to="/auth" replace />;
  }
  return <Navigate to={getHomePathForRole(user.role)} replace />;
}

export function App() {
  const location = useLocation();
  const isAuthRoute = location.pathname.startsWith('/auth');
  const isMatchRoute = location.pathname.startsWith('/match');

  return (
    <WsSessionProvider>
      <svg
        className="app-scratches"
        viewBox="0 0 1280 720"
        preserveAspectRatio="none"
        aria-hidden="true"
      >
        <path d="M44 18 L48 112 M46 128 L47 162" stroke="#ECEAE4" strokeWidth="1" fill="none" />
        <path d="M1236 520 L1232 670 M1234 490 L1235 508" stroke="#ECEAE4" strokeWidth="1" fill="none" />
        <path d="M16 690 L98 692" stroke="#A63A2E" strokeWidth="1" fill="none" />
      </svg>

      <Navbar />

      <main
        className={`app-main ${isAuthRoute ? 'app-main--centered' : ''} ${
          isMatchRoute ? 'app-main--match' : ''
        }`}
      >
        <Routes>
          <Route path="/auth" element={<AuthView />} />
          <Route
            path="/lobby"
            element={
              <ProtectedRoute allowedRoles={['PLAYER', 'MODERATOR']}>
                <LobbyView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/leaderboard"
            element={
              <ProtectedRoute allowedRoles={['PLAYER', 'MODERATOR']}>
                <LeaderboardView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/history"
            element={
              <ProtectedRoute allowedRoles={['PLAYER', 'MODERATOR']}>
                <HistoryView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/moderation"
            element={
              <ProtectedRoute allowedRoles={['MODERATOR']}>
                <ModerationView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/match/:matchId"
            element={
              <ProtectedRoute allowedRoles={['PLAYER', 'MODERATOR']}>
                <MatchView />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin"
            element={
              <ProtectedRoute allowedRoles={['ADMIN']}>
                <AdminView />
              </ProtectedRoute>
            }
          />
          <Route path="/" element={<RootRedirect />} />
          <Route path="*" element={<RootRedirect />} />
        </Routes>
      </main>
    </WsSessionProvider>
  );
}
