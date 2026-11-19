import { AuthError } from '../../services/auth';

/**
 * Human-readable auth errors. The API already returns specific messages; this
 * adds the next step for the failures a user can actually act on.
 */
export function authErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof AuthError) {
    switch (error.code) {
      case 'email_not_configured':
        return 'Email delivery is temporarily unavailable on the server. Try again later or contact support.';
      case 'email_delivery_failed':
        return 'The verification email could not be sent. Try again in a moment. If it keeps failing, contact support.';
      case 'resend_too_soon':
        return 'Please wait a few seconds before requesting another code.';
      case 'no_workspace':
        return 'This account has no active workspace. Ask a workspace owner to invite you.';
      case 'rate_limited':
        return 'Too many attempts. Wait a minute and try again.';
      case 'network_error':
        return 'Cannot reach the PONDO server. Check your connection and try again.';
      default:
        return error.message;
    }
  }
  return error instanceof Error ? error.message : fallback;
}
