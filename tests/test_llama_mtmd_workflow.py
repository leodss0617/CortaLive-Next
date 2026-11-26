from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github/workflows/build-llama-mtmd-android.yml'
DOC = ROOT / 'docs/llama-mtmd-android.md'


class LlamaMtmdWorkflowTests(unittest.TestCase):
    def test_workflow_runs_for_relevant_pull_requests_and_is_read_only(self):
        text = WORKFLOW.read_text(encoding='utf-8')
        self.assertIn('pull_request:', text)
        self.assertIn('branches: [main]', text)
        self.assertIn('.github/workflows/build-llama-mtmd-android.yml', text)
        self.assertIn('tests/test_llama_mtmd_workflow.py', text)
        self.assertIn('permissions:\n  contents: read', text)
        self.assertIn('workflow_dispatch:', text)
        self.assertIn('timeout-minutes: 90', text)
        self.assertNotRegex(text, r'(?m)^\s+push:')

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

    def test_build_uses_host_cmake_ninja_and_static_cxx_runtime(self):
        text = WORKFLOW.read_text(encoding='utf-8')
        self.assertIn('cmake --version', text)
        self.assertIn('ninja --version', text)
        self.assertNotIn('\"cmake;', text)
        self.assertNotIn('\"ninja;', text)
        self.assertIn('-DANDROID_STL=c++_static', text)
        self.assertIn('libc++_shared.so', text)
        self.assertNotIn('android-actions/setup-android', text)
        self.assertNotIn('sdkmanager', text)
        self.assertIn('ANDROID_HOME/ndk/${ANDROID_NDK_VERSION}', text)

    def test_dynamic_dependencies_fail_closed_unless_verified_android_system_libraries(self):
        text = WORKFLOW.read_text(encoding='utf-8')
        self.assertIn('sysroot/usr/lib/aarch64-linux-android', text)
        self.assertIn('Unknown dynamic dependency', text)
        self.assertIn('libc++_shared.so', text)

    def test_documentation_names_source_pin_and_manual_download(self):
        text = DOC.read_text(encoding='utf-8')
        self.assertIn('SmolVLM2', text)
        self.assertIn('Run workflow', text)
        self.assertIn('SHA256SUMS', text)
        self.assertIn('android-28', text)
        self.assertIn('SmolVLM2-500M-Video-Instruct-Q8_0.gguf', text)
        self.assertIn('mmproj-SmolVLM2-500M-Video-Instruct-Q8_0.gguf', text)
        self.assertIn('437 MB', text)
        self.assertIn('109 MB', text)
        self.assertIn('ccd7aae', text)


if __name__ == '__main__':
    unittest.main()
