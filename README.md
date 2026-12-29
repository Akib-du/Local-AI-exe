# Local AI Studio — Windows EXE build

This repository builds the Local AI Studio 0.4 source package on a Windows GitHub Actions runner.

## Required source upload
Upload `Local_AI_Studio_0.4_Integrated_Source.zip` to the repository root. The archive should contain the application source folder, including `requirements.txt` and `LocalAIStudio.spec`.

## Build
After uploading the ZIP, GitHub Actions starts automatically. You can also open **Actions → Build Local AI Studio Windows EXE → Run workflow**.

The build artifact is a portable Windows x64 ZIP containing the packaged application. It is not an installer wizard. Model weights and inference runtime downloads are separate from the application package.

## Important
The EXE is built on GitHub's Windows runner. It must still be tested on the target Windows laptop before calling it release-ready.
