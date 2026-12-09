import { Suspense, lazy } from 'react';
import { QueryClientProvider } from '@tanstack/react-query';
import { queryClientInstance } from '@/lib/query-client';
import { AuthProvider } from '@/lib/AuthContext';
import { ThemeProvider } from '@/lib/themeContext';
import { I18nProvider } from '@/lib/i18n';
import { RegionalProvider } from '@/lib/regional';

const VoiceProvider = lazy(() => import('@/voice/VoiceProvider'));
const Toaster = lazy(() => import('@/components/ui/toaster').then((m) => ({ default: m.Toaster })));

/**
 * Dashboard/auth provider stack, split out of the entry bundle: a marketing
 * visitor renders with none of these contexts (marketing has its own
 * Language/Country providers and copy), so App.jsx only mounts this once a
 * non-marketing route is seen — and then keeps it mounted, so the voice
 * call and session survive route changes exactly as before. On app/auth
 * hard loads /dict-preload.js preloads this chunk in parallel with the
 * entry, so the split costs no extra round trip there.
 */
export default function AppProviders({ children }) {
  return (
    <AuthProvider>
      <ThemeProvider>
        <I18nProvider>
          <RegionalProvider>
            <QueryClientProvider client={queryClientInstance}>
              {/* The voice call lives at the app root, outside any page, so it
                  survives route changes: the floating pill and the call itself
                  keep running while the owner works elsewhere. */}
              <Suspense fallback={children}>
                <VoiceProvider>{children}</VoiceProvider>
              </Suspense>
              <Suspense fallback={null}><Toaster /></Suspense>
            </QueryClientProvider>
          </RegionalProvider>
        </I18nProvider>
      </ThemeProvider>
    </AuthProvider>
  );
}
