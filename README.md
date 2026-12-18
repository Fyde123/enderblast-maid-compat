# EnderBlast Maid Compatibility

Forge 1.20.1 compatibility source for **Epic Fight 20.15.4**, **Touhou Little Maid 1.5.3**, **EpicFight × TouhouLittleMaid 1.3.6**, and **Weapons of Miracles 2.0.171**.

The source package is stored as `source-project.tar.gz.b64`. GitHub Actions reconstructs it, downloads the matching EF-TLM addon dependency from Modrinth, then runs ForgeGradle to compile and reobfuscate the installable JAR.

## Build

Open **Actions → Build EnderBlast Maid Compat → Run workflow**. A push to `main` also starts a build.

When the workflow succeeds, open its run, scroll to **Artifacts**, and download `enderblast-maid-compat`. Install the JAR in the Minecraft `mods` folder alongside the exact compatible mod versions listed above.

## Mod features in the source

- Maid-only skill book with ID `ef_tlm_wom_compat:ender_blast`.
- Skill registration for WOM's `wom:ender_blaster`.
- Maid AI adapter reusing the original WOM Ender Blaster attack animations.
- No player input required for maid firing.

## Compatibility / test status

This is an experimental community compatibility patch, not an official addon. A successful ForgeGradle build confirms compilation and reobfuscation only; it does **not** prove in-game behavior. The mod still needs Minecraft client/server gameplay testing for animation sync, projectile targeting, reload behavior, and combat AI.

The patch uses WOM's one-hand attack animations. Player-only input, camera, and other player-specific skill controls are not directly available to maid AI.
