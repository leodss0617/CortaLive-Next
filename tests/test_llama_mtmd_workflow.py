from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github/workflows/build-llama-mtmd-android.yml'
DOC = ROOT / 'docs/llama-mtmd-android.md'


class LlamaMtmdWorkflowTests(unittest.TestCase):
    def test_workflow_is_manual_and_read_only(self):
        text = WORKFLOW.read_text(encoding='utf-8')
        self.assertRegex(text, r'(?m)^on:\s*\n\s+workflow_dispatch:\s*$')
        self.assertIn('permissions:\n  contents: read', text)
        self.assertNotRegex(text, r'(?m)^\s+(push|pull_request|schedule):')

    def test_source_and_android_target_are_pinned(self):
        text = WORKFLOW.read_text(encoding='utf-8')
        self.assertIn('https://github.com/ggml-org/llama.cpp.git', text)
        self.assertRegex(text, r'LLAMA_CPP_COMMIT:\s+[0-9a-f]{40}')
        self.assertIn('ANDROID_ABI=arm64-v8a', text)
        self.assertIn('ANDROID_PLATFORM=android-28', text)
        self.assertIn('--target llama-mtmd-cli', text)

    def test_artifact_checks_architecture_and_carries_hash_and_dependency_notes(self):
        text = WORKFLOW.read_text(encoding='utf-8')
        self.assertIn('AArch64', text)
        self.assertIn('SHA256SUMS', text)
        self.assertIn('if [ -f \"$runtime\" ]; then sha256sum', text)
        self.assertIn('DEPENDENCIES.txt', text)
        self.assertIn('upload-artifact@v4', text)
        self.assertIn('llama-mtmd-android-arm64.tar.gz', text)

    def test_documentation_names_source_pin_and_manual_download(self):
        text = DOC.read_text(encoding='utf-8')
        self.assertIn('SmolVLM2', text)
        self.assertIn('Run workflow', text)
        self.assertIn('SHA256SUMS', text)
        self.assertIn('android-28', text)


if __name__ == '__main__':
    unittest.main()
