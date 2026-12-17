/**
 * Node.js-specific filesystem helper exported exclusively via `skin-cancer-ai/node`
 * so the root package stays free of Node built-ins and browser/Edge compatible.
 */

import { readFile, stat } from "node:fs/promises";
import { basename, extname } from "node:path";

import { ValidationError } from "./errors.js";
import type { NamedImageInput } from "./types.js";

const MIME_BY_EXT: Record<string, string> = {
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
};

export interface ImageFromFileOptions {
  filename?: string | undefined;
  contentType?: string | undefined;
}

/**
 * Load a local image file in Node.js for use with `client.predict(...)`.
 * Validates file existence, regular-file status, and non-empty byte size.
 */
export async function imageFromFile(
  filePath: string,
  options: ImageFromFileOptions = {},
): Promise<NamedImageInput> {
  if (typeof filePath !== "string" || !filePath.trim()) {
    throw new ValidationError("filePath must be a non-empty string.");
  }

  let fileStat;
  try {
    fileStat = await stat(filePath);
  } catch (err) {
    throw new ValidationError(`Image file not found: ${basename(filePath)}`, {
      cause: err,
    });
  }

  if (!fileStat.isFile()) {
    throw new ValidationError(`Path is not a regular file: ${basename(filePath)}`);
  }
  if (fileStat.size === 0) {
    throw new ValidationError("Image file is empty.");
  }

  const buffer = await readFile(filePath);
  if (buffer.byteLength === 0) {
    throw new ValidationError("Image file is empty.");
  }

  const filename = options.filename?.trim() || basename(filePath);
  const inferredMime = MIME_BY_EXT[extname(filename).toLowerCase()] ?? "application/octet-stream";

  return {
    data: new Uint8Array(buffer.buffer, buffer.byteOffset, buffer.byteLength),
    filename,
    contentType: options.contentType?.trim() || inferredMime,
  };
}
