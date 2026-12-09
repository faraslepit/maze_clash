import { Navigate } from 'react-router-dom';
import type { ReactNode } from 'react';
import { getHomePathForRole, useAuth } from '../state/authContext';
import type { UserRole } from '../types/contracts';

export interface ProtectedRouteProps {
  allowedRoles: UserRole[];
  children: ReactNode;
}

export function ProtectedRoute({ allowedRoles, children }: ProtectedRouteProps) {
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

  if (!allowedRoles.includes(user.role)) {
    return <Navigate to={getHomePathForRole(user.role)} replace />;
  }

  return <>{children}</>;
}
