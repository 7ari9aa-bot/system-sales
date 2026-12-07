import { useEffect } from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '@/lib/AuthContext';
import { needsAppChoice } from '@/lib/apps';
import UserNotRegisteredError from '@/components/UserNotRegisteredError';
import { useT } from '@/lib/i18n';

const DefaultFallback = () => (
  <div className="fixed inset-0 flex items-center justify-center">
    <div className="w-8 h-8 border-4 border-slate-200 border-t-slate-800 rounded-full animate-spin"></div>
  </div>
);

export default function ProtectedRoute({ fallback = <DefaultFallback />, unauthenticatedElement }) {
  const { user, isAuthenticated, isLoadingAuth, authChecked, authError, checkUserAuth } = useAuth();
  const location = useLocation();
  const t = useT();
  const returnTo = `${location.pathname}${location.search}${location.hash}`;

  useEffect(() => {
    if (!authChecked && !isLoadingAuth) {
      checkUserAuth();
    }
  }, [authChecked, isLoadingAuth, checkUserAuth]);

  if (isLoadingAuth || !authChecked) {
    return fallback;
  }

  if (authError) {
    if (authError.type === 'user_not_registered') {
      return <UserNotRegisteredError />;
    }
    if (authError.type === 'auth_unavailable') {
      return (
        <div className="fixed inset-0 grid place-items-center bg-background p-6">
          <div className="max-w-md text-center">
            <p className="text-sm text-muted-foreground" role="alert">
              {authError.message || t('auth.sessionCheckFailed', 'Could not verify your session. Check your connection and try again.')}
            </p>
            <button
              type="button"
              onClick={() => { void checkUserAuth(); }}
              className="mt-4 h-10 rounded-lg bg-primary px-4 text-sm font-medium text-primary-foreground"
            >
              {t('common.retry', 'Try again')}
            </button>
          </div>
        </div>
      );
    }
    return unauthenticatedElement ?? <Navigate to={`/login?returnTo=${encodeURIComponent(returnTo)}`} replace />;
  }

  if (!isAuthenticated) {
    return unauthenticatedElement ?? <Navigate to={`/login?returnTo=${encodeURIComponent(returnTo)}`} replace />;
  }

  // Sign-in never asks about the app — except on a new device with several
  // apps and no last app. Then the one-click choice screen answers it,
  // and the deep link that brought the user here survives the picker.
  // The picker itself and the new-app flow are exempt, or the gate would
  // loop on its own answers.
  if (
    needsAppChoice(user) &&
    location.pathname !== "/choose-app" &&
    location.pathname !== "/apps/new"
  ) {
    return <Navigate to={`/choose-app?returnTo=${encodeURIComponent(returnTo)}`} replace />;
  }

  return <Outlet />;
}
