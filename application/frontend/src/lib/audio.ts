/**
 * Browser Web Audio helpers:
 * - Captures microphone PCM frames and encodes 16 kHz mono RIFF WAV (no ffmpeg needed server-side)
 * - Streams live normalized FFT frequency bar levels for real waveform visualization
 * - Plays base64 WAV replies from local Piper TTS with clean barge-in cancellation
 */

function downsampleTo16k(input: Float32Array, inputSampleRate: number): Float32Array {
  if (inputSampleRate === 16000) return input;
  const ratio = inputSampleRate / 16000;
  const outLength = Math.max(1, Math.round(input.length / ratio));
  const result = new Float32Array(outLength);
  for (let i = 0; i < outLength; i += 1) {
    const start = Math.floor(i * ratio);
    const end = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    let count = 0;
    for (let j = start; j < end; j += 1) {
      sum += input[j] ?? 0;
      count += 1;
    }
    result[i] = count > 0 ? sum / count : 0;
  }
  return result;
}

export function encodeWav16k(chunks: Float32Array[], sourceRate: number): Blob {
  let total = 0;
  for (const c of chunks) total += c.length;
  const merged = new Float32Array(total);
  let offset = 0;
  for (const c of chunks) {
    merged.set(c, offset);
    offset += c.length;
  }
  const resampled = downsampleTo16k(merged, sourceRate);
  const buffer = new ArrayBuffer(44 + resampled.length * 2);
  const view = new DataView(buffer);

  const writeStr = (off: number, str: string) => {
    for (let i = 0; i < str.length; i += 1) view.setUint8(off + i, str.charCodeAt(i));
  };

  writeStr(0, "RIFF");
  view.setUint32(4, 36 + resampled.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, 16000, true);
  view.setUint32(28, 32000, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, resampled.length * 2, true);

  let pos = 44;
  for (let i = 0; i < resampled.length; i += 1) {
    const s = Math.max(-1, Math.min(1, resampled[i] ?? 0));
    view.setInt16(pos, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    pos += 2;
  }
  return new Blob([buffer], { type: "audio/wav" });
}

export interface MicSession {
  stop: () => Promise<Blob>;
  cancel: () => void;
}

export async function startMicCapture(
  onLevels: (bars: number[]) => void,
  barCount = 24,
  deviceId?: string
): Promise<MicSession> {
  if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
    throw new Error("Microphone capture is unavailable in this browser environment.");
  }
  const useExactDevice =
    Boolean(deviceId) &&
    deviceId !== "default" &&
    !String(deviceId).startsWith("winmm:") &&
    !String(deviceId).startsWith("sd:");
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: useExactDevice ? { deviceId: { exact: deviceId } } : true,
  });
  const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
  if (!AudioCtx) {
    stream.getTracks().forEach((t) => t.stop());
    throw new Error("Web Audio API is unavailable in this browser.");
  }

  const ctx = new AudioCtx();
  const source = ctx.createMediaStreamSource(stream);
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 64;
  const freqData = new Uint8Array(analyser.frequencyBinCount);
  const processor = ctx.createScriptProcessor(4096, 1, 1);
  const chunks: Float32Array[] = [];

  processor.onaudioprocess = (ev) => {
    const channel = ev.inputBuffer.getChannelData(0);
    chunks.push(new Float32Array(channel));
  };

  source.connect(analyser);
  analyser.connect(processor);
  processor.connect(ctx.destination);

  let rafId = 0;
  let active = true;
  const pump = () => {
    if (!active) return;
    analyser.getByteFrequencyData(freqData);
    const out: number[] = [];
    for (let i = 0; i < barCount; i += 1) {
      const idx = Math.floor((i / barCount) * freqData.length);
      out.push((freqData[idx] ?? 0) / 255);
    }
    onLevels(out);
    rafId = window.requestAnimationFrame(pump);
  };
  pump();

  const cleanup = async () => {
    active = false;
    window.cancelAnimationFrame(rafId);
    onLevels([]);
    processor.disconnect();
    analyser.disconnect();
    source.disconnect();
    stream.getTracks().forEach((t) => t.stop());
    if (ctx.state !== "closed") {
      await ctx.close().catch(() => {});
    }
  };

  return {
    stop: async () => {
      const rate = ctx.sampleRate || 44100;
      await cleanup();
      return encodeWav16k(chunks, rate);
    },
    cancel: () => {
      void cleanup();
    },
  };
}

export function playBase64Wav(
  b64: string,
  callbacks?: { onStart?: () => void; onEnd?: () => void },
  opts?: { volume?: number; outputDeviceId?: string }
): () => void {
  if (!b64) {
    callbacks?.onEnd?.();
    return () => {};
  }
  try {
    const binary = window.atob(b64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    const blob = new Blob([bytes], { type: "audio/wav" });
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    if (opts?.volume !== undefined) {
      audio.volume = Math.max(0, Math.min(1, Number(opts.volume)));
    }
    const sinkTarget = opts?.outputDeviceId;
    const sinkAudio = audio as unknown as { setSinkId?: (id: string) => Promise<void> };
    if (
      sinkTarget &&
      sinkTarget !== "default" &&
      !sinkTarget.startsWith("winmm:") &&
      !sinkTarget.startsWith("sd:") &&
      typeof sinkAudio.setSinkId === "function"
    ) {
      void sinkAudio.setSinkId(sinkTarget).catch(() => {});
    }
    callbacks?.onStart?.();
    const finish = () => {
      URL.revokeObjectURL(url);
      callbacks?.onEnd?.();
    };
    audio.onended = finish;
    audio.onerror = finish;
    void audio.play().catch(finish);
    return () => {
      audio.pause();
      finish();
    };
  } catch {
    callbacks?.onEnd?.();
    return () => {};
  }
}

export async function listBrowserAudioDevices(): Promise<{
  microphones: Array<{ id: string; label: string }>;
  speakers: Array<{ id: string; label: string }>;
}> {
  if (typeof navigator === "undefined" || !navigator.mediaDevices?.enumerateDevices) {
    return { microphones: [], speakers: [] };
  }
  try {
    const devs = await navigator.mediaDevices.enumerateDevices();
    return {
      microphones: devs
        .filter((d) => d.kind === "audioinput")
        .map((d, i) => ({ id: d.deviceId, label: d.label || `Browser Microphone ${i + 1}` })),
      speakers: devs
        .filter((d) => d.kind === "audiooutput")
        .map((d, i) => ({ id: d.deviceId, label: d.label || `Browser Speaker ${i + 1}` })),
    };
  } catch {
    return { microphones: [], speakers: [] };
  }
}
