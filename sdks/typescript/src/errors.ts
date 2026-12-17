/**
 * Typed SDK exception hierarchy with automatic credential and token redaction.
 */

const BEARER_PATTERN = /(Bearer\s+)[A-Za-z0-9._-]+/gi;
const API_KEY_PATTERN = /\bsk_(?:live|test)_[A-Za-z0-9._-]+\b/g;

/**
 * Scrub Bearer tokens, `sk_live_` / `sk_test_` tokens, and explicit secret strings
 * from error messages or diagnostic strings.
 */
export function redactSecrets(
  text: string,
  secrets: ReadonlyArray<string | null | undefined> = [],
): string {
  let cleaned = text;
  for (const secret of secrets) {
    if (secret && secret.length >= 4) {
      cleaned = cleaned.split(secret).join("[REDACTED]");
    }
  }
  cleaned = cleaned.replace(BEARER_PATTERN, "$1[REDACTED]");
  cleaned = cleaned.replace(API_KEY_PATTERN, "[REDACTED_API_KEY]");
  return cleaned;
}

export interface SkinCancerAIErrorOptions {
  statusCode?: number | null | undefined;
  errorCode?: string | null | undefined;
  requestId?: string | null | undefined;
  detail?: string | null | undefined;
  retryAfter?: number | null | undefined;
  secrets?: ReadonlyArray<string | null | undefined> | undefined;
  cause?: unknown;
}

export class SkinCancerAIError extends Error {
  readonly statusCode: number | null;
  readonly errorCode: string | null;
  readonly requestId: string | null;
  readonly detail: string | null;
  readonly retryAfter: number | null;

  constructor(message: string, options: SkinCancerAIErrorOptions = {}) {
    const secrets = options.secrets ?? [];
    const safeMessage = redactSecrets(message, secrets);
    super(safeMessage, options.cause !== undefined ? { cause: options.cause } : undefined);

    this.name = new.target.name;
    Object.setPrototypeOf(this, new.target.prototype);

    this.statusCode = options.statusCode ?? null;
    this.errorCode = options.errorCode ?? null;
    this.requestId = options.requestId ?? null;
    this.detail = options.detail ? redactSecrets(options.detail, secrets) : null;
    this.retryAfter = options.retryAfter ?? null;
  }

  toJSON(): Record<string, string | number | null> {
    return {
      name: this.name,
      message: this.message,
      statusCode: this.statusCode,
      errorCode: this.errorCode,
      requestId: this.requestId,
      detail: this.detail,
      retryAfter: this.retryAfter,
    };
  }
}

export class AuthenticationError extends SkinCancerAIError {}
export class ValidationError extends SkinCancerAIError {}
export class NotFoundError extends SkinCancerAIError {}
export class RateLimitError extends SkinCancerAIError {}
export class ServerError extends SkinCancerAIError {}
export class APIConnectionError extends SkinCancerAIError {}
export class APITimeoutError extends SkinCancerAIError {}
export class RequestAbortedError extends SkinCancerAIError {}
