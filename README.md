# EF-TLM × Weapons of Miracles — Maid Ender Blast (Forge 1.20.1)

Version 1.1.0 experimental compatibility mod for Minecraft 1.20.1 Forge 47.4.4, Epic Fight 20.15.4, Touhou Little Maid 1.5.3, EpicFight × Touhou Little Maid 1.3.6, and Weapons of Miracles 2.0.171.

## What is included

- Maid-only Ender Blast Skill Book: `ef_tlm_wom_compat:ender_blast_skill_book`.
- Skill ID `ef_tlm_wom_compat:ender_blast`, registered for WOM's `wom:ender_blaster`.
- The adapter plays the original WOM animation accessors. WOM's own animation attack code creates its original server-side EnderBullet projectiles; no substitute bullet is used.
- One-Hand attack set remains supported.
- Two-Hand uses the complete exposed WOM attack set:
  - Auto combo 1–4, Tishnaw, and Tomahawk.
  - Shoot 1–4 (Shoot 4 is the laser).
  - Left/right directional shots and left/right layed shots.
  - Left/right evade moves.
  - Air-shot, Pistolero dash-shot, and reload.
  - Idle, walk, and aiming living motions remain controlled by WOM's weapon capability.
- Tactical AI: target acquisition up to 64 blocks, firing envelope up to 52 blocks, approach/flanking navigation, mid-range strafing, lateral evades, Tomahawk/Pistolero dash attacks, close-range combo chains, and a leap/vault attempt followed by WOM's air-shot.

## Important: activating Two-Hand mode

The patch reads the **resolved WOM weapon style** from `MaidPatch`; it does not force a fake Two-Hand state. WOM 2.0.171 selects Two-Hand only when an Ender Blaster is in **both the main hand and offhand**. Give the maid a second `wom:ender_blaster` in her offhand. With only one blaster, WOM's capability resolves to One-Hand.

## Get the skill book

Altar recipe: 1 Book + 1 Diamond + 1 Ender Pearl, Altar Power 1.0.

For testing:

```mcfunction
/give @p ef_tlm_wom_compat:ender_blast_skill_book
```

Hold the book and right-click the maid to teach her. Give the maid an Ender Blaster in her main hand, set her task to Fight Mode, and give her an enemy target. Add a second Ender Blaster to the offhand for Two-Hand mode.

## Build and dependencies

GitHub Actions reconstructs the source archive, then ForgeGradle downloads the exact compile-only references using pinned CurseMaven and Modrinth Maven coordinates. The third-party mods are not bundled into this compatibility JAR.

The installable file is produced with the ForgeGradle `reobfJar` task. Download the artifact named `enderblast-maid-compat-1.1.0` from the successful workflow run.

## Verification and limitations

A successful ForgeGradle build verifies compilation and reobfuscation; it does **not** prove in-game behavior. This project has not yet been tested in a live Minecraft client/server. Please test offhand equipment persistence, animation synchronization, vault movement, attack damage, projectile targeting, reload cadence, and multiplayer behavior.

The automatic target scan acquires vanilla `Monster` entities when the maid has no valid current target. Existing assigned targets are retained while alive, hostile, and within the detection radius. The vault is a tactical leap using WOM's evade animation and air-shot, not a full pathfinding parkour system that can guarantee traversal of every obstacle.
