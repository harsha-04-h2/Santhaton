from fastapi.testclient import TestClient

from config import Settings
from main import create_app
from schemas import NLPClassification
from agents.research_agent import VeritasResearchAgent
from tests.test_credibility_and_pipeline import FakeLLMService, FakeTavilyService


def test_unified_text_contract(monkeypatch):
    import main

    class Agent(VeritasResearchAgent):
        def __init__(self, cfg):
            super().__init__(cfg, llm=FakeLLMService('true_claim'), tavily=FakeTavilyService('true_claim'))

    async def classifier(text, cfg):
        return NLPClassification(label='real', fake_probability=0.2, real_probability=0.8,
                                 confidence=0.8, inference_latency_ms=12)

    monkeypatch.setattr(main, 'VeritasResearchAgent', Agent)
    monkeypatch.setattr(main, 'classify', classifier)
    client = TestClient(create_app(Settings(TAVILY_API_KEY='test')))
    result = client.post('/api/analyze', data={'input_type': 'text', 'text': 'NASA launched the James Webb telescope in 2021.'})
    assert result.status_code == 200, result.text
    body = result.json()
    assert body['id'] == body['investigation_id']
    assert body['credibility_score'] == body['evidence_score']
    assert body['fake_probability'] == 0.2
    assert body['real_probability'] == 0.8


def test_missing_configuration_and_invalid_modality():
    client = TestClient(create_app(Settings(TAVILY_API_KEY='')))
    assert client.post('/api/analyze', data={'input_type': 'text', 'text': 'The moon orbits Earth.'}).status_code == 503
    assert client.post('/api/analyze', data={'input_type': 'video', 'text': 'invalid'}).status_code == 422
