import unittest
import io
import zipfile
import xml.etree.ElementTree as ET
from fastapi.testclient import TestClient
import main

class VerificationTests(unittest.TestCase):
    def test_is_folder_match(self):
        # Test exact match
        self.assertTrue(main.is_folder_match("0704", "0704"))
        
        # Test date variations with years
        self.assertTrue(main.is_folder_match("2026-07-04", "07.04"))
        self.assertTrue(main.is_folder_match("2026.07.04", "07-04"))
        self.assertTrue(main.is_folder_match("07/04", "2026-07-04"))
        
        # Test spacing and case insensitivity
        self.assertTrue(main.is_folder_match("Presentation 0704", "presentation 07-04"))
        self.assertTrue(main.is_folder_match("팀1 발표자료", "팀1발표자료"))
        
        # Test non-match
        self.assertFalse(main.is_folder_match("0704", "0705"))
        self.assertFalse(main.is_folder_match("2026-07-04", "2026-07-05"))

    def test_redirect_middleware(self):
        client = TestClient(main.app)
        # Verify direct IP request NO LONGER redirects to cdoeroom.cloud, returns 200 OK
        response = client.get("/login", headers={"Host": "61.33.623.204"}, follow_redirects=False)
        self.assertEqual(response.status_code, 200)

        # Verify host name request (e.g. cdoeroom.cloud) doesn't redirect
        response = client.get("/login", headers={"Host": "cdoeroom.cloud"}, follow_redirects=False)
        # Should return 200 OK since it's authenticated or just rendering login page
        self.assertEqual(response.status_code, 200)

    def test_root_requires_authentication(self):
        client = TestClient(main.app)
        # Verify root path redirects to /login when unauthenticated
        response = client.get("/", headers={"Host": "cdoeroom.cloud"}, follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["Location"], "/login")

    def test_hwpx_parsing(self):
        # Create a dummy HWPX zip
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            xml_content = """<?xml version="1.0" encoding="UTF-8"?>
            <hp:section xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">
                <hp:p><hp:t>이것은 테스트용 한글 파일입니다. 감사합니다.</hp:t></hp:p>
            </hp:section>
            """
            z.writestr("Contents/section0.xml", xml_content)
        
        text = main.get_hwpx_text(buf.getvalue())
        self.assertIn("감사합니다", text)

if __name__ == "__main__":
    unittest.main()
