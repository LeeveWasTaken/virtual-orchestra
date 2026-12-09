// Fetch a piece's document, parse it and pack one unit (packed.ts), away from the page: the parsed document is
// garbage the moment it is packed, and this worker's whole heap goes when the page terminates it.
//   page -> {url, unit}        -> {piece: PackedPiece} (its typed arrays transferred) or {error}
import { pack, transferables } from "./packed";
import type { PieceV2 } from "./piece-v2";

const scope = self as unknown as { onmessage: ((e: MessageEvent) => void) | null; postMessage(m: unknown, transfer?: Transferable[]): void };

scope.onmessage = async (e: MessageEvent) => {
  const { url, unit } = e.data as { url: string; unit: number };
  try {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
    const piece = pack((await res.json()) as PieceV2, new URL(".", url).href, unit);
    scope.postMessage({ piece }, transferables(piece));
  } catch (err) {
    scope.postMessage({ error: String((err as Error)?.message ?? err) });
  }
};
