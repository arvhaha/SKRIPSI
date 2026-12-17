import json
import unittest
from pathlib import Path
from unittest.mock import patch

import backend_fastapi.app as app_module
from backend_core.services import refresh_service


class AdminRefreshTests(unittest.TestCase):
    def test_manual_refresh_records_success_state_for_follow_up_requests(self):
        workspace_tmp = Path.cwd() / "tmp"
        workspace_tmp.mkdir(exist_ok=True)
        state_path = workspace_tmp / "test_auto_refresh_state.json"
        state_path.unlink(missing_ok=True)
        try:
            refresh_result = {
                "status": "ok",
                "message": "Refresh selesai.",
                "stdout": "",
            }

            with (
                patch.object(refresh_service, "AUTO_REFRESH_STATE_PATH", state_path),
                patch.object(
                    refresh_service,
                    "_get_latest_dataset_observation_date",
                    return_value=None,
                ),
                patch.object(
                    refresh_service,
                    "refresh_live_prediction_sources",
                    return_value=refresh_result,
                ),
            ):
                response = app_module.refresh_admin_predictions()

            self.assertEqual(response.status, "ok")
            self.assertEqual(response.message, "Refresh selesai.")
            self.assertTrue(state_path.exists())
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["lastAttemptTrigger"], "admin_manual_refresh")
            self.assertEqual(state["lastAttemptStatus"], "success")
        finally:
            state_path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
