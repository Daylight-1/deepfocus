"""pytest 共享配置

这里的测试分两类：
  tests/unit/    纯函数，不连库不调模型（ms 级）
  tests/api/     走 ASGI client，需要测试库（以后加）
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))          # 让测试能 import scripts.eval.check_retrieval
sys.path.insert(0, str(ROOT / "src"))  # deepfocus 包
