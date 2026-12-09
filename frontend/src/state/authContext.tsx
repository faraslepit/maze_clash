import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { apiClient, type ApiClient } from '../api/client';
import type { LoginRequest, RegisterRequest, UserDTO, UserRole } from '../types/contracts';

export interface AuthContextValue {
  user: UserDTO | null;
  token: string | null;
  isAuthenticated: boolean;
  isInitializing: boolean;
  login: (payload: LoginRequest) => Promise<UserDTO>;
  register: (payload: RegisterRequest) => Promise<UserDTO>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function getHomePathForRole(role: UserRole): string {
  return role === 'ADMIN' ? '/admin' : '/lobby';
}

export interface AuthProviderProps {
  children: ReactNode;
  client?: ApiClient;
}

export function AuthProvider({ children, client = apiClient }: AuthProviderProps) {
  const [user, setUser] = useState<UserDTO | null>(null);
  const [token, setToken] = useState<string | null>(() => client.getToken());
  const [isInitializing, setIsInitializing] = useState<boolean>(() => client.getToken() !== null);

  const logout = useCallback(() => {
    client.clearToken();
    setToken(null);
    setUser(null);
    setIsInitializing(false);
  }, [client]);

  useEffect(() => {
    client.setUnauthorizedHandler(() => {
      setToken(null);
      setUser(null);
      setIsInitializing(false);
    });
    return () => {
      client.setUnauthorizedHandler(undefined);
    };
  }, [client]);

  useEffect(() => {
    const existingToken = client.getToken();
    if (!existingToken) {
      setIsInitializing(false);
      return;
    }

    let cancelled = false;
    setIsInitializing(true);
    client
      .me()
      .then((profile) => {
        if (!cancelled) {
          setToken(client.getToken());
          setUser(profile);
        }
      })
      .catch(() => {
        if (!cancelled) {
          client.clearToken();
          setToken(null);
          setUser(null);
        }
      })
      .finally(() => {
        if (!cancelled) {
          setIsInitializing(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [client]);

  const login = useCallback(
    async (payload: LoginRequest): Promise<UserDTO> => {
      const result = await client.login(payload);
      client.setToken(result.access_token);
      setToken(result.access_token);
      setUser(result.user);
      return result.user;
    },
    [client],
  );

  const register = useCallback(
    async (payload: RegisterRequest): Promise<UserDTO> => {
      return client.register(payload);
    },
    [client],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      token,
      isAuthenticated: user !== null && token !== null,
      isInitializing,
      login,
      register,
      logout,
    }),
    [user, token, isInitializing, login, register, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider');
  }
  return ctx;
}
