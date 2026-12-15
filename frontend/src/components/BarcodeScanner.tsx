import { useEffect, useRef, useState } from "react";
import { Html5Qrcode } from "html5-qrcode";
import { Camera, RefreshCw, Upload, X } from "lucide-react";

interface BarcodeScannerProps {
  onDetected: (code: string) => void;
  onClose: () => void;
}

export function BarcodeScanner({ onDetected, onClose }: BarcodeScannerProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const html5Ref = useRef<Html5Qrcode | null>(null);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [deviceIndex, setDeviceIndex] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [focusHint, setFocusHint] = useState(false);

  const stopAll = () => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (html5Ref.current) {
      html5Ref.current.stop().catch(() => {});
      html5Ref.current = null;
    }
  };

  useEffect(() => {
    let active = true;
    const hasNative = "BarcodeDetector" in window;

    async function start() {
      stopAll();
      setError(null);
      try {
        const allDevices = await navigator.mediaDevices.enumerateDevices();
        const videoDevices = allDevices.filter((d) => d.kind === "videoinput");
        if (active) setDevices(videoDevices);

        const selectedDevice =
          videoDevices[deviceIndex]?.deviceId || undefined;

        if (hasNative) {
          const stream = await navigator.mediaDevices.getUserMedia({
            video: selectedDevice
              ? { deviceId: { exact: selectedDevice } }
              : { facingMode: { ideal: "environment" } },
            audio: false,
          });
          if (!active) {
            stream.getTracks().forEach((t) => t.stop());
            return;
          }
          streamRef.current = stream;
          if (videoRef.current) {
            videoRef.current.srcObject = stream;
            await videoRef.current.play();
          }

          const BarcodeDetectorCtor = (
            window as unknown as {
              BarcodeDetector: new (opts: { formats: string[] }) => {
                detect: (src: HTMLVideoElement) => Promise<Array<{ rawValue: string }>>;
              };
            }
          ).BarcodeDetector;
          const detector = new BarcodeDetectorCtor({
            formats: [
              "ean_13",
              "ean_8",
              "upc_a",
              "upc_e",
              "code_128",
              "code_39",
              "qr_code",
            ],
          });

          const tick = async () => {
            if (!active || !videoRef.current) return;
            try {
              const codes = await detector.detect(videoRef.current);
              if (codes.length > 0 && codes[0].rawValue) {
                stopAll();
                onDetected(codes[0].rawValue);
                return;
              }
            } catch {
              // ignore frame errors
            }
            if (active) requestAnimationFrame(tick);
          };
          requestAnimationFrame(tick);
        } else {
          const scanner = new Html5Qrcode("hi-barcode-fallback");
          html5Ref.current = scanner;
          await scanner.start(
            selectedDevice
              ? { deviceId: { exact: selectedDevice } }
              : { facingMode: "environment" },
            { fps: 10, qrbox: { width: 250, height: 150 } },
            (decodedText) => {
              if (!active) return;
              stopAll();
              onDetected(decodedText);
            },
            () => {}
          );
        }
      } catch (err) {
        if (active) {
          setError(
            err instanceof Error
              ? err.message
              : "No se pudo acceder a la cámara"
          );
        }
      }
    }

    start();
    return () => {
      active = false;
      stopAll();
    };
  }, [deviceIndex]);

  const handleTapFocus = async () => {
    const track = streamRef.current?.getVideoTracks()[0];
    if (!track) return;
    setFocusHint(true);
    setTimeout(() => setFocusHint(false), 700);
    try {
      await track.applyConstraints({
        advanced: [{ focusMode: "continuous" } as MediaTrackConstraintSet],
      });
    } catch {
      // ignore if unsupported
    }
  };

  const handleFileFallback = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const scanner = new Html5Qrcode("hi-barcode-file-tmp");
      const text = await scanner.scanFile(file, false);
      onDetected(text);
    } catch {
      setError("No se detectó ningún código de barras en la foto.");
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/90 flex flex-col">
      <div className="flex items-center justify-between px-4 py-3 text-white bg-[#14171A]">
        <div className="flex items-center gap-2 font-semibold">
          <Camera className="w-5 h-5 text-[#D97706]" />
          <span>Escanear código</span>
        </div>
        <div className="flex items-center gap-2">
          {devices.length > 1 && (
            <button
              type="button"
              onClick={() => setDeviceIndex((i) => (i + 1) % devices.length)}
              className="px-3 py-1.5 rounded-lg bg-slate-800 text-xs flex items-center gap-1.5"
            >
              <RefreshCw className="w-4 h-4" />
              Lente
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              stopAll();
              onClose();
            }}
            className="p-2 rounded-lg bg-slate-800"
            aria-label="Cerrar escáner"
          >
            <X className="w-5 h-5" />
          </button>
        </div>
      </div>

      <div
        className="relative flex-1 flex items-center justify-center overflow-hidden"
        onClick={handleTapFocus}
      >
        {"BarcodeDetector" in window ? (
          <video
            ref={videoRef}
            playsInline
            muted
            className="w-full h-full object-cover"
          />
        ) : (
          <div id="hi-barcode-fallback" className="w-full max-w-md" />
        )}

        <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
          <div
            className={`w-64 h-36 border-2 rounded-xl transition-colors ${
              focusHint ? "border-[#2563EB]" : "border-[#D97706]"
            }`}
          />
        </div>

        {error && (
          <div className="absolute bottom-20 mx-4 bg-red-600/90 text-white px-4 py-2 rounded-lg text-sm">
            {error}
          </div>
        )}
      </div>

      <div className="p-4 bg-[#14171A] text-white flex items-center justify-between gap-3">
        <span className="text-xs text-slate-300">
          Toca la pantalla para enfocar
        </span>
        <label className="cursor-pointer px-3 py-2 rounded-lg bg-[#2563EB] text-xs font-medium flex items-center gap-1.5">
          <Upload className="w-4 h-4" />
          Foto de respaldo
          <input
            type="file"
            accept="image/*"
            capture="environment"
            className="hidden"
            onChange={handleFileFallback}
          />
        </label>
      </div>
      <div id="hi-barcode-file-tmp" className="hidden" />
    </div>
  );
}
