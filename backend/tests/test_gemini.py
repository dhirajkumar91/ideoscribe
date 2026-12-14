import json

from research_core.providers.llm.gemini import GeminiProvider
from research_core.adapters.pdf_adapter import PDFAdapter
from research_core.services.paper_analysis import PaperAnalysisService

def main():
    """Run the opt-in live Gemini PDF smoke check manually."""
    pdf_path = r"sample_papers\improving performance (1).pdf"
    provider = GeminiProvider()
    pdf_adapter = PDFAdapter()
    service = PaperAnalysisService(provider=provider, pdf_adapter=pdf_adapter)

    print("Starting Gemini PDF analysis...")
    result = service.analyze(pdf_path)
    print("\n========== PAPER ANALYSIS RESULT ==========\n")
    print(json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False))
    print("\n========== TEST SUCCESSFUL ==========")


if __name__ == "__main__":
    main()
