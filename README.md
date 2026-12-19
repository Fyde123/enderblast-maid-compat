# EF-TLM × Weapons of Miracles — Maid Ender Blast (Forge 1.20.1)

Version **1.9.1 WOM Anti-Stun Tag Guard** targets Minecraft 1.20.1 Forge 47.4.4, Epic Fight 20.15.4, Touhou Little Maid 1.5.3, EpicFight × Touhou Little Maid 1.3.6, and Weapons of Miracles 2.0.171.

## Why 1.9.1 builds on the 1.9.0 stability rollback

Version 1.8.0 introduced custom animation blending and per-mob Epic Fight attack-animation inspection. After reports of client crashes and worse combat behavior, those additions have been removed. Version 1.9.0 returns to the previously compiled 1.7 controller structure and keeps Epic Fight/WOM's native animation transition timing (transition modifier 0.0F). No custom MobPatch or AttackAnimation inspection is performed on enemy mobs.

## 1.9.1 crash guard and retained 1.9.0 behavior

- The next attack chain waits until near the end of the current attack animation, preserving its recovery pose instead of cutting immediately after hit contact.
- Native Epic Fight/WOM transition timing is retained; no custom 0.06-second animation blend override is sent.
- Combat strafe velocity eases in more gently to reduce sudden sideways snaps.
- Enemy threat analysis uses vanilla swing progress, target assignment, aggressive state, facing, approach velocity, melee reach, and the Attack Damage attribute. High-damage threats receive higher priority and a longer dodge cooldown.
- The threat analyzer does not inspect enemy Epic Fight MobPatch instances. This intentionally removes the extra runtime path introduced in 1.8.0.
- Dodge directions require collision clearance and a safe landing/support block. If every direction is unsafe, the maid holds position rather than stepping off a ledge.
- Close melee checks 27 block-only rays spanning three attack origins, three horizontal hitbox samples, and three target heights. At most two rays may be blocked before the controller refuses to start the close-range attack.
- Catch-up teleport is only attempted while the maid is grounded and not swimming. Safe landing search is anchored to the maid's current elevation, not the target's elevation.
- Teleport positions must have sturdy support, open headroom, no fluid, and no listed hazard blocks. Candidate positions remain only 3–5.2 blocks from the target.
- Jump recovery uses a lower first impulse and one small second impulse; the third vertical impulse is disabled.
- Tall-target aerial attacks remain available only when the target is within one block of the maid's elevation and the forward landing path has support at multiple samples. The controller no longer adds a second vertical impulse to this attack.

## 1.9.1 WOM anti-stun tag guard

- Adds a Forge `LivingTickEvent` sanitizer at `EventPriority.HIGHEST`, ahead of WOM and Epic Fight's normal-priority entity-tick handlers.
- Removes only malformed tags containing `anti_stunlock:`: empty or nonnumeric multiplier/tick fields, non-finite float values, invalid prefixes, or a malformed animation-phase field.
- Preserves tags that pass the same float and phase-field parsing assumptions used by WOM's anti-stun logic.
- Does not alter attack animations, projectiles, timing, targeting, navigation, or the existing tactical controller.

## Earlier combat behavior retained

- Automatic hostile target detection, Ender Blaster shooting, One-Hand/Two-Hand WOM moves, and water-aware navigation.
- Suppression of TLM owner-follow teleport during active combat, with return-to-owner navigation when combat ends.
- Wall-aware firing position search and close-melee obstruction handling.
- Existing EnderBullet projectile spawning and native WOM attack animations.
- Two-Hand requires an Ender Blaster in both the maid's main hand and offhand.

## Combat settings

- New target detection range: 64 blocks.
- Ranged firing range: up to 48 blocks.
- Preferred ranged distance: around 22 blocks.
- Target memory leash: 256 blocks, with catch-up attempted when the target is more than 32 blocks away.

## Skill book

Altar recipe: 1 Book + 1 Diamond + 1 Ender Pearl, Altar Power 1.0.

```mcfunction
/give @p ef_tlm_wom_compat:ender_blast_skill_book
```

Hold the book and right-click the maid, then set her task to Fight Mode.

## Build and test status

GitHub Actions reconstructs the source archive, overlays the reviewed 1.9.0 controller, and builds/reobfuscates with ForgeGradle. Download the artifact named `enderblast-maid-compat-1.9.1` from the successful workflow run.

Build success verifies compilation and reobfuscation, not client stability or gameplay behavior. The 20:17:21 crash in the supplied 19 December 2026 log was traced to WOM's `BasicMultipleAttackAnimation.applyAntiStunLock` parsing an empty string while an Ender Blaster attack animation was processing a hit. Version 1.9.1 adds a pre-WOM tag sanitizer to remove malformed `anti_stunlock` tags before normal-priority attack handling. This is a targeted defensive fix; it does not prove there are no other runtime issues. In-game testing is still required for animation feel, teleport placement, melee obstruction detection, and fall-damage behavior.