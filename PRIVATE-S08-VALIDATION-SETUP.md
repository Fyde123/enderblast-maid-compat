# Private S08 validation bridge setup

This bridge uses a standard GitHub-hosted runner for the public helper repository and checks out the private audit branch only with a fine-grained read-only token. It does not upload private source files, logs, build outputs, or JAR artifacts.

## One-time setup

1. In GitHub, open **Settings → Developer settings → Personal access tokens → Fine-grained tokens**.
2. Generate a token with resource owner **Fyde123** and repository access limited to **only** `ender-blast-maid-compat` (the private repository).
3. Grant **Contents: Read-only**. Do not grant Contents write, Actions write, Administration, or other permissions. Choose a short expiration.
4. Copy the token. Never paste it into ChatGPT, an issue, a commit, a workflow file, or a log.
5. Open the public helper repository **Fyde123/enderblast-maid-compat** and go to **Settings → Secrets and variables → Actions → New repository secret**.
6. Set the secret name to `PRIVATE_REPO_READ_TOKEN` and paste the token as its value.

## Start private validation

After saving the secret, re-run the latest **Private S08 Wesker Validation (free public runner)** workflow run from the Actions page. The token check then enables the private checkout and validation steps.

## What the workflow does

- Checks out only `s08-wesker-source-id-audit` from the private repository.
- Runs Python tactic regressions and the S01-S07 headless suite with 24 stress seeds.
- Reconstructs the pinned Forge source, compiles the custom Dedicated Server probe, launches Minecraft 1.20.1 Forge, checks S01-S07 runtime gates, and builds/verifies the compatibility JAR.
- Does not upload the private source, logs, runtime reports, build outputs, or JAR from the public workflow. It deletes the private checkout and temporary outputs at job completion.

The token is exposed only to the token-check step and the `actions/checkout` input. The checkout uses `persist-credentials: false`; the Python tests and Gradle build do not receive the token as an environment variable.

After validation is finished, revoke the fine-grained token and delete the repository secret.
