"use client";

import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { Modal } from "@/components/ui/Modal";
import { readSiteCode } from "@/lib/auth-schemas";

/* BarcodeDetector is missing from TypeScript's DOM types. */
interface Detector {
  detect: (source: HTMLVideoElement) => Promise<ReadonlyArray<{ rawValue: string }>>;
}
type DetectorConstructor = new (options: { formats: string[] }) => Detector;

function createDetector(): Detector | null {
  const scope = window as unknown as { BarcodeDetector?: DetectorConstructor };
  try {
    return scope.BarcodeDetector ? new scope.BarcodeDetector({ formats: ["qr_code"] }) : null;
  } catch {
    return null;
  }
}

const SCAN_INTERVAL_MS = 200;

interface QrScannerProps {
  open: boolean;
  onClose: () => void;
  onCode: (code: string) => void;
}

export default function QrScanner({ open, onClose, onCode }: QrScannerProps) {
  const t = useTranslations("enrol");
  return (
    <Modal open={open} onClose={onClose} title={t("scanTitle")} description={t("scanBody")}>
      <CameraView onCode={onCode} />
    </Modal>
  );
}

function CameraView({ onCode }: { onCode: (code: string) => void }) {
  const t = useTranslations("enrol");
  const video = useRef<HTMLVideoElement>(null);
  const [problem, setProblem] = useState<"scanDenied" | "scanUnsupported" | null>(null);
  // Kept current without restarting the camera when the parent re-renders.
  const report = useRef(onCode);
  useEffect(() => {
    report.current = onCode;
  }, [onCode]);

  useEffect(() => {
    let active = true;
    let stream: MediaStream | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const run = async () => {
      const detector = createDetector();
      const element = video.current;
      if (!detector || !element || !navigator.mediaDevices) {
        setProblem("scanUnsupported");
        return;
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "environment" },
        });
        // Closed while the permission prompt was up: release the camera.
        if (!active) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }
        element.srcObject = stream;
        await element.play();
      } catch {
        if (active) setProblem("scanDenied");
        return;
      }

      const scan = async () => {
        if (!active) return;
        const found = await detector.detect(element).catch(() => []);
        if (!active) return;
        const code = found.map((item) => readSiteCode(item.rawValue)).find((item) => item !== null);
        if (code) report.current(code);
        else timer = setTimeout(scan, SCAN_INTERVAL_MS);
      };
      await scan();
    };
    void run();

    return () => {
      active = false;
      clearTimeout(timer);
      stream?.getTracks().forEach((track) => track.stop());
    };
  }, []);

  if (problem) {
    return (
      <p role="alert" className="border rule-dashed p-5 leading-relaxed">
        {t(problem)}
      </p>
    );
  }
  return (
    <video
      ref={video}
      muted
      playsInline
      aria-label={t("scanTitle")}
      className="aspect-square w-full bg-panel-obsidian object-cover"
    />
  );
}
