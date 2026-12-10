import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../state/authContext';
import { MazeMarkIcon } from './Icons';

export function Navbar() {
  const { user, isAuthenticated, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  const handleLogout = () => {
    logout();
    navigate('/auth', { replace: true });
  };

  return (
    <header className="navbar">
      <div className="navbar__left">
        <Link
          to={isAuthenticated && user ? (user.role === 'ADMIN' ? '/admin' : '/lobby') : '/auth'}
          className="navbar__brand"
        >
          <MazeMarkIcon />
          <span>Maze Clash</span>
        </Link>

        {isAuthenticated && user && (
          <nav className="navbar__nav" aria-label="Основная навигация">
            {user.role === 'ADMIN' ? (
              <Link
                to="/admin"
                className={`navbar__link ${
                  location.pathname.startsWith('/admin') ? 'navbar__link--active' : ''
                }`}
              >
                Панель администратора
              </Link>
            ) : (
              <>
                <Link
                  to="/lobby"
                  className={`navbar__link ${
                    location.pathname.startsWith('/lobby') ? 'navbar__link--active' : ''
                  }`}
                >
                  Лобби
                </Link>
                <Link
                  to="/leaderboard"
                  className={`navbar__link ${
                    location.pathname.startsWith('/leaderboard') ? 'navbar__link--active' : ''
                  }`}
                >
                  Лидерборд
                </Link>
                <Link
                  to="/history"
                  className={`navbar__link ${
                    location.pathname.startsWith('/history') ? 'navbar__link--active' : ''
                  }`}
                >
                  История
                </Link>
                {user.role === 'MODERATOR' && (
                  <Link
                    to="/moderation"
                    className={`navbar__link ${
                      location.pathname.startsWith('/moderation') ? 'navbar__link--active' : ''
                    }`}
                  >
                    Модерация
                  </Link>
                )}
              </>
            )}
          </nav>
        )}
      </div>

      {isAuthenticated && user && (
        <div className="navbar__right">
          <span className="navbar__user">{user.username}</span>
          <span className="role-badge">{user.role}</span>
          <button type="button" className="btn btn--compact" onClick={handleLogout}>
            Выйти
          </button>
        </div>
      )}
    </header>
  );
}
