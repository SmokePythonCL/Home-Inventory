import { useEffect, useState } from "react";
import QRCode from "qrcode";

interface QRCodeSvgProps {
  value: string;
  size?: number;
  className?: string;
  /** Replaces the default, which repeats the value. */
  alt?: string;
}

export function QRCodeSvg({ value, size = 160, className = "", alt }: QRCodeSvgProps) {
  const [dataUrl, setDataUrl] = useState<string>("");

  useEffect(() => {
    let active = true;
    QRCode.toDataURL(value, {
      width: size,
      margin: 1,
      color: {
        dark: "#14171A",
        light: "#FFFFFF",
      },
    })
      .then((url) => {
        if (active) setDataUrl(url);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [value, size]);

  if (!dataUrl) {
    return (
      <div
        style={{ width: size, height: size }}
        className={`bg-slate-200 dark:bg-slate-700 animate-pulse rounded ${className}`}
      />
    );
  }

  return (
    <img
      src={dataUrl}
      alt={alt ?? `QR ${value}`}
      width={size}
      height={size}
      className={`rounded border border-slate-200 bg-white p-1 ${className}`}
    />
  );
}
