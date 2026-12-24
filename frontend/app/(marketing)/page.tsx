import { BlueprintFeatureGrid } from "@/components/marketing/BlueprintFeatureGrid";
import { BlueprintFooter } from "@/components/marketing/BlueprintFooter";
import { BlueprintHero } from "@/components/marketing/BlueprintHero";
import { RoiAndPricing } from "@/components/marketing/RoiAndPricing";
import { SiteHeader } from "@/components/marketing/SiteHeader";
import { SkipLink } from "@/components/marketing/SkipLink";
import { TerraProofBand } from "@/components/marketing/TerraProofBand";
import { VoiceCompanionShowcase } from "@/components/marketing/VoiceCompanionShowcase";
import { VoicePreviewProvider } from "@/components/marketing/VoicePreview";

export default function LandingPage() {
  return (
    <div data-surface="light" className="bg-surface">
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
