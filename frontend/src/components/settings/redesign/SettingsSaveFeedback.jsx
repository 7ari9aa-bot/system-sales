/**
 * The ONE save-confirmation mechanism for settings (finding 6).
 *
 * Before this, every page confirmed differently and mostly invisibly:
 * `SavedLine` / notices render at the TOP of the page, so an owner who
 * toggled something three groups down saw nothing — a silent save reads
 * as a broken one. The pattern now (Linear/Stripe shape):
 *
 * - Instant saves (toggles, selects, blur-saved text) confirm with a
 *   fixed «✓ تم الحفظ» pill at the bottom of the viewport — visible from
 *   any scroll position, auto-dismisses, never blocks the next edit.
 * - A failed save shows a red pill with the Arabic error that STAYS
 *   until dismissed or the next save — failures are never silent.
 * - Typed-text forms that need review before saving keep the explicit
 *   save/discard bar (`SettingsSaveBar` in SettingsRow.jsx / receipt).
 *   Never mix the two on one control.
 *
 * Adoption for page slices: call `useSaveFeedback()` and
 * `notifySaved()` / `notifySaveError(message)` after the server answers,
 * or render `SavedLine` (RedesignRows) which already forwards here.
 * `useRegistryAutosave` forwards its savedKey/error automatically.
 * Outside the provider the hook returns no-ops, so pages still render in
 * isolation (tests, old shell).
 */
import React from "react";
import { useT } from "@/lib/i18n";

const SaveFeedbackContext = React.createContext(null);

export const SAVE_FEEDBACK_DISMISS_MS = 2600;

/** Pure state step, pinned by tests: success replaces, error replaces. */
export function saveFeedbackReducer(state, action) {
  switch (action.type) {
    case "saved":
      return { kind: "saved", message: action.message || "", seq: (state?.seq || 0) + 1 };
    case "error":
      return { kind: "error", message: action.message || "", seq: (state?.seq || 0) + 1 };
    case "dismiss":
      return null;
    default:
      return state;
  }
}

export function SettingsSaveFeedbackProvider({ children, initialFeedback = null }) {
  const t = useT();
  const [feedback, dispatch] = React.useReducer(saveFeedbackReducer, initialFeedback);

  const notifySaved = React.useCallback((message) => {
    dispatch({ type: "saved", message });
  }, []);
  const notifySaveError = React.useCallback((message) => {
    dispatch({ type: "error", message });
  }, []);
  const dismiss = React.useCallback(() => dispatch({ type: "dismiss" }), []);

  // Success is quiet and brief; an error stays until the owner dismisses
  // it or saves again — auto-hiding a failure is a silent failure.
  React.useEffect(() => {
    if (feedback?.kind !== "saved") return undefined;
    const id = window.setTimeout(dismiss, SAVE_FEEDBACK_DISMISS_MS);
    return () => window.clearTimeout(id);
  }, [feedback, dismiss]);

  const value = React.useMemo(
    () => ({ notifySaved, notifySaveError, dismissSaveFeedback: dismiss }),
    [notifySaved, notifySaveError, dismiss],
  );

  return (
    <SaveFeedbackContext.Provider value={value}>
      {children}
      {feedback && (
        <div
          data-testid="settings-save-feedback"
          data-kind={feedback.kind}
          role={feedback.kind === "error" ? "alert" : "status"}
          className={`rs-save-feedback ${feedback.kind === "error" ? "rs-save-feedback-error" : ""}`}
        >
          <span aria-hidden="true">{feedback.kind === "error" ? "!" : "✓"}</span>
          <span className="min-w-0 break-words">
            {feedback.message ||
              (feedback.kind === "error"
                ? t("settings.redesign.saveFailed", "لم يُحفظ. حاول مرة أخرى.")
                : t("settings.redesign.saved", "تم الحفظ"))}
          </span>
          {feedback.kind === "error" && (
            <button
              type="button"
              onClick={dismiss}
              aria-label={t("settings.redesign.dismiss", "إغلاق")}
              className="rs-save-feedback-close"
            >
              ✕
            </button>
          )}
        </div>
      )}
    </SaveFeedbackContext.Provider>
  );
}

const NOOP_FEEDBACK = {
  notifySaved: () => {},
  notifySaveError: () => {},
  dismissSaveFeedback: () => {},
};

export function useSaveFeedback() {
  return React.useContext(SaveFeedbackContext) || NOOP_FEEDBACK;
}
