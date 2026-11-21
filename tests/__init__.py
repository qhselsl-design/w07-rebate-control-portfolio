# 테스트는 항상 가짜 AI로 돈다 (Gemini 키가 설정된 컴퓨터에서도 API를 부르지 않고 결과가 늘 같게).
# Gemini 모드는 tests/test_gemini.py에서 호출 함수를 바꿔 끼워 검사한다.
import os
import tempfile

os.environ["W07_AI_MODE"] = "가짜"
os.environ["GEMINI_API_KEY"] = "-"  # 설정 파일의 실제 키를 읽지 않게 (가짜 값이라 호출해도 바로 실패)
# 첨부 파일 보관함·AI 저장 답도 테스트마다 임시 폴더를 써서 실제 data/ 를 건드리지 않는다
os.environ["W07_ATTACH_DIR"] = tempfile.mkdtemp(prefix="w07_attach_")
