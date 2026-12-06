"""Test environment: isolated temp DB/model, no random chaos from the mock storefront."""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="pricetracker_")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["MODEL_PATH"] = f"{_tmp}/model.pkl"
os.environ["MOCK_FAILURE_RATE"] = "0"
