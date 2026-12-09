// The decode worker: one WebCodecs AudioDecoder per track, packets fetched by HTTP Range, blocks sent straight to
// the mixer worklet over a MessageChannel. All the logic is in decoder.ts (tested in Node with a fake codec); this
// file only binds it to the browser.
//
//   main -> {type: "init", init: StreamInit, port}     port = the channel to the mixer
//   main -> {type: "stats"}                            -> {type: "stats", stats}
//   -> main: {type: "progress", loaded, total, label}, {type: "buffered", epoch}, {type: "warning" | "error", message}
import { type Codec, type CodecOutput, type SinkMessage, type StreamInit, StreamDecoder } from "./decoder";
import { PACKET_US } from "./stream";

const scope = self as unknown as { onmessage: ((e: MessageEvent) => void) | null; postMessage(m: unknown, transfer?: Transferable[]): void };
let decoder: StreamDecoder | null = null;

function makeCodec(sampleRate: number) {
  return (_track: number, description: Uint8Array, channels: number, onOutput: (o: CodecOutput) => void, onError: (e: unknown) => void): Codec => {
    const config: AudioDecoderConfig = { codec: "opus", sampleRate, numberOfChannels: channels, description };
    const dec = new AudioDecoder({ output: (ad) => onOutput(ad as unknown as CodecOutput), error: onError });
    dec.configure(config);
    return {
      decode(packet, timestamp) {
        // every Opus packet decodes on its own state: "key" (there are no delta frames)
        dec.decode(new EncodedAudioChunk({ type: "key", timestamp, duration: PACKET_US, data: packet }));
      },
      restart() {
        // reset drops what is queued; never flush here: a flush resets the decoder's state mid-stream (spike S1)
        dec.reset();
        dec.configure(config);
      },
      close() {
        if (dec.state !== "closed") dec.close();
      },
    };
  };
}

async function fetchAll(url: string): Promise<ArrayBuffer> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.arrayBuffer();
}

let byob = true; // read response bodies straight into our own buffers, where the browser can

/** Bytes [start, end) of a file, read into `into` without an intermediate buffer where the browser supports BYOB
 * readers on fetch bodies (Chrome and WebView2 do). The memory of `into` is handed to the stream and comes back
 * under the returned view. */
async function fetchRange(url: string, start: number, end: number, signal: AbortSignal, into: Uint8Array): Promise<Uint8Array> {
  const r = await fetch(url, { headers: { Range: `bytes=${start}-${end - 1}` }, signal });
  if (r.status === 200) return new Uint8Array(await r.arrayBuffer()); // the server ignored Range: this is the whole file
  if (r.status !== 206) throw new Error(`${url}: HTTP ${r.status}`);
  const need = end - start;
  if (byob && r.body && into.byteLength >= need) {
    let reader: ReadableStreamBYOBReader | null = null;
    try {
      reader = r.body.getReader({ mode: "byob" });
    } catch {
      byob = false; // not a byte stream here
    }
    if (reader) {
      let buffer = into.buffer as ArrayBuffer;
      let got = 0;
      while (got < need) {
        const { value, done } = await reader.read(new Uint8Array(buffer, got, need - got));
        if (!value) break;
        buffer = value.buffer as ArrayBuffer;
        got += value.byteLength;
        if (done) break;
      }
      void reader.cancel().catch(() => {});
      if (got !== need) throw new Error(`${url}: asked for ${need} bytes, the server sent ${got}`);
      return new Uint8Array(buffer, 0, need);
    }
  }
  return new Uint8Array(await r.arrayBuffer());
}

scope.onmessage = (e: MessageEvent) => {
  const m = e.data as { type: string; init?: StreamInit; port?: MessagePort };
  if (m.type === "init") {
    const port = m.port!;
    const init = m.init!;
    if (typeof AudioDecoder === "undefined") {
      scope.postMessage({ type: "error", message: "This browser has no WebCodecs AudioDecoder, which the orchestra needs to play." });
      return;
    }
    decoder = new StreamDecoder(init, {
      makeCodec: makeCodec(init.sampleRate),
      fetchAll,
      fetchRange,
      post: (msg, transfer) => port.postMessage(msg, transfer),
      notify: (msg) => scope.postMessage(msg),
    });
    port.onmessage = (ev: MessageEvent) => decoder!.onSink(ev.data as SinkMessage);
    decoder.load().catch((err) => scope.postMessage({ type: "error", message: String((err as Error)?.message ?? err) }));
  } else if (m.type === "stats") {
    scope.postMessage({ type: "stats", stats: decoder ? { ...decoder.stats } : null });
  }
};
