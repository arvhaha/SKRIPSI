import asyncio
import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from fastapi import BackgroundTasks

import backend_fastapi.app as app_module
from backend_core.services import refresh_service


class AdminRefreshTests(unittest.TestCase):
    def setUp(self):
        workspace_tmp = Path.cwd() / "tmp"
        workspace_tmp.mkdir(exist_ok=True)
        self.state_path = workspace_tmp / "test_auto_refresh_state.json"
        self.state_path.unlink(missing_ok=True)
        self.state_path_patcher = patch.object(
            refresh_service,
            "AUTO_REFRESH_STATE_PATH",
            self.state_path,
        )
        self.state_path_patcher.start()

    def tearDown(self):
        self.state_path_patcher.stop()
        self.state_path.unlink(missing_ok=True)

    def test_manual_refresh_returns_before_background_job_finishes(self):
        background_tasks = BackgroundTasks()
        refresh_result = {
            "status": "ok",
            "message": "Refresh selesai.",
            "stdout": "",
        }

        with (
            patch.object(
                refresh_service,
                "_get_latest_dataset_observation_date",
                return_value=None,
            ),
            patch.object(
                refresh_service,
                "refresh_live_prediction_sources",
                return_value=refresh_result,
            ) as refresh_runner,
        ):
            response = app_module.refresh_admin_predictions(background_tasks)

            self.assertEqual(response.status, "queued")
            self.assertEqual(len(background_tasks.tasks), 1)
            refresh_runner.assert_not_called()
            queued_state = json.loads(self.state_path.read_text(encoding="utf-8"))
            self.assertEqual(queued_state["lastAttemptStatus"], "queued")

            asyncio.run(background_tasks())

        refresh_runner.assert_called_once_with()
        completed_state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(completed_state["lastAttemptTrigger"], "admin_manual_refresh")
        self.assertEqual(completed_state["lastAttemptStatus"], "success")

    def test_manual_refresh_does_not_queue_duplicate_active_job(self):
        self.state_path.write_text(
            json.dumps(
                {
                    "lastAttemptAt": datetime.now(
                        ZoneInfo(refresh_service.AUTO_REFRESH_TIMEZONE)
                    ).isoformat(),
                    "lastAttemptTrigger": "admin_manual_refresh",
                    "lastAttemptStatus": "running",
                }
            ),
            encoding="utf-8",
        )
        background_tasks = BackgroundTasks()

        response = app_module.refresh_admin_predictions(background_tasks)

        self.assertEqual(response.status, "running")
        self.assertEqual(len(background_tasks.tasks), 0)

    def test_refresh_status_reports_completed_job(self):
        self.state_path.write_text(
            json.dumps(
                {
                    "lastAttemptStatus": "success",
                    "lastMessage": "Refresh selesai.",
                    "latestDatasetDateAfter": "2026-12-17",
                }
            ),
            encoding="utf-8",
        )

        response = app_module.get_admin_refresh_status()

        self.assertEqual(response.status, "success")
        self.assertIn("2026-12-17", response.message)

    def test_refresh_status_reports_interrupted_stale_job(self):
        stale_time = datetime.now(
            ZoneInfo(refresh_service.AUTO_REFRESH_TIMEZONE)
        ) - timedelta(seconds=refresh_service.ACTIVE_REFRESH_MAX_AGE_SECONDS + 1)
        self.state_path.write_text(
            json.dumps(
                {
                    "lastAttemptAt": stale_time.isoformat(),
                    "lastAttemptStatus": "running",
                }
            ),
            encoding="utf-8",
        )

        response = app_module.get_admin_refresh_status()

        self.assertEqual(response.status, "error")
        self.assertIn("terhenti", response.message.lower())

    def test_automatic_refresh_reuses_active_admin_reservation(self):
        refresh_service.queue_admin_refresh()

        with patch.object(
            refresh_service,
            "refresh_live_prediction_sources",
        ) as refresh_runner:
            result = refresh_service.ensure_live_prediction_sources_fresh(
                trigger="api_live_predictions"
            )

        self.assertEqual(result["status"], "skipped")
        refresh_runner.assert_not_called()

    def test_http_refresh_endpoint_is_declared_as_202_accepted(self):
        route = next(
            route
            for route in app_module.app.routes
            if getattr(route, "path", None) == "/api/admin/refresh"
        )

        self.assertEqual(route.status_code, 202)


if __name__ == "__main__":
    unittest.main()
