import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { afterEach, describe, expect, it } from "vitest";

import { SkinCancerAIClient, ValidationError } from "../src/index.js";
import { imageFromFile } from "../src/node.js";

function dummyApiKey(): string {
  return "sk_" + "live_nodehelper0000.syntheticmocktokenvalue456";
}

describe("skin-cancer-ai/node helpers", () => {
  const tempDirs: string[] = [];

  afterEach(async () => {
    while (tempDirs.length > 0) {
      const dir = tempDirs.pop();
      if (dir) {
        await rm(dir, { recursive: true, force: true });
      }
    }
  });

  it("reads local image file cleanly and integrates with SkinCancerAIClient.predict", async () => {
    const dir = await mkdtemp(join(tmpdir(), "scai-ts-node-"));
    tempDirs.push(dir);
    const pngPath = join(dir, "sample-lesion.png");
    const pngBytes = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    await writeFile(pngPath, pngBytes);

    const prepared = await imageFromFile(pngPath);
    expect(prepared.filename).toBe("sample-lesion.png");
    expect(prepared.contentType).toBe("image/png");
    expect(prepared.data).toBeInstanceOf(Uint8Array);
    expect((prepared.data as Uint8Array).byteLength).toBe(pngBytes.byteLength);

    let capturedFilename: string | null = null;
    let capturedType: string | null = null;
    const client = new SkinCancerAIClient({
      baseURL: "https://api.example.com",
      apiKey: dummyApiKey(),
      fetch: async (_input, init) => {
        const form = init?.body as FormData;
        const part = form.get("image") as File;
        capturedFilename = part.name;
        capturedType = part.type;
        return new Response(
          JSON.stringify({
            request_id: "req-node-1",
            model_id: "mobilenet_v3_large_vit8788",
            architecture: "mobilenet_v3_large_256",
            predicted_index: 0,
            predicted_label: "benign",
            label_mapping_verified: true,
            confidence: 0.88,
            probabilities: { benign: 0.88, malignant: 0.12 },
            inference_time_ms: 9.5,
            timestamp: "2026-12-17T10:00:00Z",
            disclaimer: "Research use only.",
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      },
    });

    const prediction = await client.predict(prepared);
    expect(prediction.predicted_label).toBe("benign");
    expect(capturedFilename).toBe("sample-lesion.png");
    expect(capturedType).toBe("image/png");
  });

  it("rejects missing paths, directories, empty files, and blank path arguments", async () => {
    const dir = await mkdtemp(join(tmpdir(), "scai-ts-node-err-"));
    tempDirs.push(dir);
    const emptyPath = join(dir, "empty.jpg");
    await writeFile(emptyPath, new Uint8Array(0));

    await expect(imageFromFile("")).rejects.toThrow(ValidationError);
    await expect(imageFromFile(join(dir, "does-not-exist.png"))).rejects.toThrow(ValidationError);
    await expect(imageFromFile(dir)).rejects.toThrow(ValidationError);
    await expect(imageFromFile(emptyPath)).rejects.toThrow(ValidationError);
  });
});
