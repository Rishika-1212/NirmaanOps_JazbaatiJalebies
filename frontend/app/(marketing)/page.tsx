import { BlueprintFeatureGrid } from "@/components/marketing/BlueprintFeatureGrid";
import { BlueprintFooter } from "@/components/marketing/BlueprintFooter";
import { BlueprintHero } from "@/components/marketing/BlueprintHero";
import { RoiAndPricing } from "@/components/marketing/RoiAndPricing";
import { SiteHeader } from "@/components/marketing/SiteHeader";
import { SkipLink } from "@/components/marketing/SkipLink";
import { TerraProofBand } from "@/components/marketing/TerraProofBand";
import { VoiceCompanionShowcase } from "@/components/marketing/VoiceCompanionShowcase";
import { VoicePreviewProvider } from "@/components/marketing/VoicePreview";

const structuredData = {
  "@context": "https://schema.org",
  "@type": "SoftwareApplication",
  name: "NirmaanOps",
  applicationCategory: "BusinessApplication",
  operatingSystem: "Web",
  inLanguage: ["en", "hi", "mr"],
  description:
    "Field updates by voice in Marathi, Hindi and English, connected to crews, cement stock and payroll.",
};

export default function LandingPage() {
  return (
    <div data-surface="light" className="bg-surface">
      <h1 className="sr-only">NirmaanOps ? Connected Construction Site Operations</h1>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(structuredData) }}
      />
      <VoicePreviewProvider>
        <SkipLink />
        <SiteHeader />
        <main id="main">
          <BlueprintHero />
          <TerraProofBand />
          <VoiceCompanionShowcase />
          <BlueprintFeatureGrid />
          <RoiAndPricing />
        </main>
        <BlueprintFooter />
      </VoicePreviewProvider>
    </div>
  );
}
