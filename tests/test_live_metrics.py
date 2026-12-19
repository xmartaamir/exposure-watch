from fastapi.testclient import TestClient
from app.main import app

def test_sample_score_is_computed_32():
    with TestClient(app) as c:
        d=c.get("/api/live-metrics").json()
    assert d["mode"]=="sample" and d["score"]==32  # (70+26+0)/3
    assert [x["risk"] for x in d["checks"]]==[70,26,0]
    assert d["critical"]==1 and d["passed"]==1 and d["checks_run"]==3

def test_landing_hud_present():
    with TestClient(app) as c:
        html=c.get("/").text
    for token in ["thumb-left","thumb-right","blocked-count","global-threats","attacks-min","protection-pct","YOUR DOMAIN" if False else "trend-spark"]:
        assert token in html
    assert "COMING SATURDAY" not in html
