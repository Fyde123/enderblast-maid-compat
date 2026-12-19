package com.fyde.eftlmwomcompat;

import com.github.tartaricacid.touhoulittlemaid.api.event.MaidTickEvent;
import com.github.tartaricacid.touhoulittlemaid.entity.passive.EntityMaid;
import net.EFTLM.EF.Capability.MaidPatch;
import net.EFTLM.EF.Skill.MaidSkillBuilder;
import net.EFTLM.EF.Skill.WeaponInnate.WeaponInnateSkill;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.Mob;
import net.minecraft.world.entity.monster.Monster;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.ClipContext;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.HitResult;
import net.minecraft.world.phys.Vec3;
import net.minecraft.core.BlockPos;
import reascer.wom.gameasset.animations.weapons.AnimsEnderblaster;
import reascer.wom.world.item.WOMItems;
import yesman.epicfight.api.animation.Animator;
import yesman.epicfight.api.animation.AnimationManager.AnimationAccessor;
import yesman.epicfight.api.animation.types.StaticAnimation;
import yesman.epicfight.world.capabilities.item.CapabilityItem;

import java.util.List;
import java.util.Map;
import java.util.WeakHashMap;

/**
 * Stable tactical controller for the WOM Ender Blaster.
 *
 * Design goals for 1.2.0:
 * - Do not spam jump/vault moves or keep replacing navigation paths.
 * - Do not add a post-attack idle timer: choose the next valid move as soon
 *   as the current WOM animation finishes.
 * - Use block-only ray tests so water itself never counts as an obstruction.
 * - Use TLM's active maid navigation; MaidNavigationManager swaps to its
 *   amphibious navigator while swimming.
 * - Dodge only when a nearby hostile is actually closing on the maid.
 *
 * WOM remains responsible for its original attack frames and EnderBullet
 * projectile spawning. No replacement projectile is created here.
 */
public final class EnderBlastMaidSkill extends WeaponInnateSkill {
    private static final double DETECTION_RANGE = 64.0D;
    private static final double ATTACK_RANGE = 48.0D;
    private static final double IDEAL_RANGE = 22.0D;
    private static final double CLOSE_COMBAT_RANGE = 5.2D;
    private static final double DASH_MIN_RANGE = 7.0D;
    private static final double DASH_MAX_RANGE = 13.0D;
    private static final double NAVIGATION_SPEED = 1.12D;

    private static final Map<EntityMaid, CombatState> STATES = new WeakHashMap<>();

    private static final class CombatState {
        private int targetScanCooldown;
        private int navigationCooldown;
        private int strafeCooldown;
        private int dashCooldown;
        private int dodgeCooldown;
        private int emergencyJumpCooldown;
        private int emergencySecondJumpTicks;
        private int stuckTicks;
        private int strafeTicks;
        private int shotsSinceReload;
        private int oneHandShotIndex;
        private int oneHandComboIndex;
        private int twoHandShotIndex;
        private int twoHandComboIndex;
        private boolean dodgeRight = true;
        private boolean hadCombatTarget;
        private Vec3 navigationGoal;
        private Vec3 lastPosition;
    }

    public EnderBlastMaidSkill(MaidSkillBuilder<?> builder) {
        super(builder);
        // Maid firing is autonomous and does not consume the player's energy.
        this.consumption = 0.0F;
        this.maxStack = 12;
    }

    @Override
    public boolean canExecute(MaidPatch<?> patch) {
        return patch != null && super.canExecute(patch)
                && patch.getWeaponInnateSkill() == this;
    }

    @Override
    public void onMaidTick(MaidTickEvent event, MaidPatch<?> patch) {
        super.onMaidTick(event, patch);
        if (patch == null) return;

        EntityMaid maid = event.getMaid();
        if (maid == null || maid.level().isClientSide) return;

        ItemStack mainHand = maid.getMainHandItem();
        if (!patch.isFightMode() || patch.getWeaponInnateSkill() != this
                || mainHand.isEmpty() || mainHand.getItem() != WOMItems.ENDER_BLASTER.get()) {
            STATES.remove(maid);
            return;
        }

        CombatState state = STATES.computeIfAbsent(maid, ignored -> new CombatState());
        tickCooldowns(state);

        LivingEntity target = resolveTarget(maid, patch, state);
        if (target == null) {
            if (state.hadCombatTarget) {
                maid.getNavigation().stop();
                state.navigationGoal = null;
                state.hadCombatTarget = false;
            }
            return;
        }
        state.hadCombatTarget = true;

        maid.getLookControl().setLookAt(target, 30.0F, 30.0F);

        double distanceSqr = maid.distanceToSqr(target);
        double distance = Math.sqrt(distanceSqr);
        boolean clearShot = hasClearBlockLine(maid, target);
        boolean inWater = maid.isInWaterOrBubble();
        boolean twoHand = patch.getHoldingItemStyle() == CapabilityItem.Styles.TWO_HAND;

        // Continue the second impulse of an emergency double-jump even while
        // an attack animation is playing.
        advanceEmergencyDoubleJump(maid, state);

        // Only dodge when a nearby hostile is actively approaching the maid.
        // This avoids random evasions and the previous restless side-to-side loop.
        if (distance <= 5.8D && state.dodgeCooldown <= 0
                && isThreatClosingOnMaid(maid, target)) {
            performPreciseDodge(maid, patch, state, twoHand);
            return;
        }

        // Detect a genuine navigation stall, not ordinary stationary firing.
        // Emergency double-jump is reserved for being trapped in water, pressed
        // against a block, or failing to make progress while a path is required.
        boolean needsReposition = !clearShot || distance > ATTACK_RANGE;
        if (updateStuckTracker(maid, state, needsReposition)) {
            boolean trappedInWater = inWater && state.stuckTicks >= 7;
            boolean pinnedByBlock = maid.horizontalCollision && state.stuckTicks >= 3;
            boolean pathStalled = state.stuckTicks >= 15;
            if (state.emergencyJumpCooldown <= 0
                    && (trappedInWater || pinnedByBlock || pathStalled)) {
                performEmergencyDoubleJump(maid, patch, target, state, twoHand, distance, inWater);
            }
        }

        // If a solid block is between the maid and the target, find a reachable
        // firing angle. Fluid is ignored in the ray test, especially underwater.
        if (!clearShot) {
            moveToClearFiringAngle(maid, target, state, inWater);
            return;
        }

        if (distance > ATTACK_RANGE) {
            navigateTo(maid, target.position(), state, NAVIGATION_SPEED, 16);
            return;
        }

        // Use direct lateral velocity for short, deliberate strafes. This runs
        // before the animation lock, so the maid can keep moving sideways while
        // WOM plays a shot instead of standing still for the whole animation.
        maintainCombatStrafe(maid, target, state, distance);

        // WOM owns the complete animation duration. The controller has no extra
        // post-shot pause: it selects another attack on the first free server tick.
        if (isEnderBlastAnimationPlaying(patch.getAnimator())) {
            return;
        }

        if (twoHand) {
            runTwoHandTactics(maid, patch, target, state, distance);
        } else {
            runOneHandTactics(maid, patch, target, state, distance);
        }
    }

    private static void tickCooldowns(CombatState state) {
        if (state.targetScanCooldown > 0) state.targetScanCooldown--;
        if (state.navigationCooldown > 0) state.navigationCooldown--;
        if (state.strafeCooldown > 0) state.strafeCooldown--;
        if (state.dashCooldown > 0) state.dashCooldown--;
        if (state.dodgeCooldown > 0) state.dodgeCooldown--;
        if (state.emergencyJumpCooldown > 0) state.emergencyJumpCooldown--;
    }

    private static LivingEntity resolveTarget(EntityMaid maid, MaidPatch<?> patch, CombatState state) {
        LivingEntity current = patch.getTarget();
        if (current != null && (!current.isAlive() || current.isRemoved()
                || current == maid || maid.isAlliedTo(current)
                || maid.distanceToSqr(current) > DETECTION_RANGE * DETECTION_RANGE)) {
            maid.setTarget(null);
            current = null;
        }
        if (current != null || state.targetScanCooldown > 0) return current;

        state.targetScanCooldown = 10;
        AABB box = maid.getBoundingBox().inflate(DETECTION_RANGE, 20.0D, DETECTION_RANGE);
        List<Monster> candidates = maid.level().getEntitiesOfClass(
                Monster.class, box,
                mob -> mob.isAlive() && !mob.isRemoved() && !maid.isAlliedTo(mob)
        );

        Monster best = null;
        double bestScore = Double.MAX_VALUE;
        for (Monster candidate : candidates) {
            double distance = maid.distanceToSqr(candidate);
            if (distance > DETECTION_RANGE * DETECTION_RANGE) continue;
            // Visible enemies are preferred; blocked enemies remain eligible so
            // the navigation system can route to an angle around the wall.
            double score = distance + (hasClearBlockLine(maid, candidate) ? 0.0D : 100.0D);
            if (score < bestScore) {
                best = candidate;
                bestScore = score;
            }
        }
        if (best != null) {
            maid.setTarget(best);
            return best;
        }
        return null;
    }

    /**
     * A collider-only ray deliberately ignores water, bubble columns and other
     * fluids. That lets the original EnderBullet attacks work while submerged,
     * without allowing shots through actual solid walls.
     */
    private static boolean hasClearBlockLine(EntityMaid maid, LivingEntity target) {
        ClipContext context = new ClipContext(
                maid.getEyePosition(),
                target.getEyePosition(),
                ClipContext.Block.COLLIDER,
                ClipContext.Fluid.NONE,
                maid
        );
        return maid.level().clip(context).getType() == HitResult.Type.MISS;
    }

    private static void moveToClearFiringAngle(EntityMaid maid, LivingEntity target,
                                               CombatState state, boolean inWater) {
        if (state.navigationCooldown > 0 && !maid.getNavigation().isDone()) return;

        Vec3 goal = findReachableFiringAngle(maid, target, inWater);
        if (goal == null) {
            // Fallback to TLM's current navigation. In water, its
            // MaidNavigationManager selects the amphibious navigator.
            goal = target.position();
        }
        navigateTo(maid, goal, state, inWater ? 1.05D : NAVIGATION_SPEED, 14);
    }

    /**
     * Sample a modest ring around the target and pick the nearest reachable
     * position with an unobstructed block-only ray to the target.
     */
    private static Vec3 findReachableFiringAngle(EntityMaid maid, LivingEntity target,
                                                 boolean inWater) {
        double[] radii = inWater
                ? new double[]{8.0D, 12.0D, 16.0D, 20.0D}
                : new double[]{10.0D, 15.0D, 20.0D, 24.0D};
        Vec3 targetEye = target.getEyePosition();
        Vec3 best = null;
        double bestDistance = Double.MAX_VALUE;

        for (double radius : radii) {
            for (int step = 0; step < 8; step++) {
                double angle = (Math.PI * 2.0D * step) / 8.0D;
                double x = target.getX() + Math.cos(angle) * radius;
                double z = target.getZ() + Math.sin(angle) * radius;
                double y = target.getY();
                BlockPos feet = BlockPos.containing(x, y, z);

                if (!maid.canPathReach(feet)) continue;

                Vec3 candidateEye = new Vec3(x, y + Math.max(1.1D, maid.getBbHeight() * 0.78D), z);
                ClipContext ray = new ClipContext(
                        candidateEye, targetEye,
                        ClipContext.Block.COLLIDER,
                        ClipContext.Fluid.NONE,
                        maid
                );
                if (maid.level().clip(ray).getType() != HitResult.Type.MISS) continue;

                double score = maid.distanceToSqr(x, y, z);
                if (score < bestDistance) {
                    bestDistance = score;
                    best = new Vec3(x, y, z);
                }
            }
            if (best != null) return best;
        }
        return null;
    }

    private static void navigateTo(EntityMaid maid, Vec3 goal, CombatState state,
                                   double speed, int refreshTicks) {
        boolean goalChanged = state.navigationGoal == null
                || state.navigationGoal.distanceToSqr(goal) > 16.0D;
        boolean pathFinished = maid.getNavigation().isDone();

        if (goalChanged || state.navigationCooldown <= 0 || pathFinished) {
            maid.getNavigation().moveTo(goal.x, goal.y, goal.z, speed);
            state.navigationGoal = goal;
            state.navigationCooldown = refreshTicks;
        }
    }

    /**
     * Track horizontal progress only while the maid actually needs to reposition.
     * Stationary firing and aiming therefore never trigger an emergency jump.
     */
    private static boolean updateStuckTracker(EntityMaid maid, CombatState state,
                                              boolean needsReposition) {
        Vec3 current = maid.position();
        if (state.lastPosition == null) {
            state.lastPosition = current;
            return false;
        }

        double dx = current.x - state.lastPosition.x;
        double dz = current.z - state.lastPosition.z;
        double horizontalProgressSqr = dx * dx + dz * dz;
        state.lastPosition = current;

        if (!needsReposition) {
            state.stuckTicks = 0;
            return false;
        }

        if (horizontalProgressSqr < 0.0016D) {
            state.stuckTicks++;
        } else {
            state.stuckTicks = 0;
        }
        return true;
    }

    /**
     * Two impulses make a real emergency double-jump. It is not part of normal
     * combat rotation: it only fires after water/block/path-stall detection.
     * The attack starts in the same tick as the first jump impulse.
     */
    private static void performEmergencyDoubleJump(EntityMaid maid, MaidPatch<?> patch,
                                                   LivingEntity target, CombatState state,
                                                   boolean twoHand, double distance,
                                                   boolean inWater) {
        Vec3 towardTarget = target.position().subtract(maid.position());
        towardTarget = new Vec3(towardTarget.x, 0.0D, towardTarget.z);
        if (towardTarget.lengthSqr() < 1.0E-4D) {
            towardTarget = new Vec3(0.0D, 0.0D, 1.0D);
        }
        towardTarget = towardTarget.normalize();

        Vec3 side = new Vec3(-towardTarget.z, 0.0D, towardTarget.x);
        state.dodgeRight = !state.dodgeRight;
        double sign = state.dodgeRight ? 1.0D : -1.0D;
        Vec3 lateral = side.scale(sign);

        // Prefer the side that has physical clearance, instead of jumping into
        // the same wall that caused the stall.
        AABB sideProbe = maid.getBoundingBox().move(lateral.scale(0.65D));
        if (!maid.level().noCollision(maid, sideProbe)) {
            lateral = lateral.scale(-1.0D);
            sideProbe = maid.getBoundingBox().move(lateral.scale(0.65D));
        }

        double forwardStrength = distance <= 6.0D ? 0.24D : 0.08D;
        Vec3 horizontalBurst = lateral.scale(0.27D).add(towardTarget.scale(forwardStrength));
        Vec3 current = maid.getDeltaMovement();

        maid.getNavigation().stop();
        state.navigationGoal = null;
        state.navigationCooldown = 0;
        state.stuckTicks = 0;
        state.strafeTicks = 0;
        state.emergencyJumpCooldown = 80;
        state.emergencySecondJumpTicks = 3;

        maid.setDeltaMovement(
                current.x * 0.20D + horizontalBurst.x,
                Math.max(current.y, inWater ? 0.46D : 0.52D),
                current.z * 0.20D + horizontalBurst.z
        );
        maid.getLookControl().setLookAt(target, 30.0F, 30.0F);

        // WOM exposes a native One-Hand jump-kick. The Two-Hand moveset has no
        // dedicated jump-kick accessor, so it uses its native close strike;
        // at longer distance it uses the native airborne shot while closing.
        if (distance <= 6.0D) {
            play(patch, twoHand
                    ? AnimsEnderblaster.ENDERBLASTER_TWOHAND_TOMAHAWK
                    : AnimsEnderblaster.ENDERBLASTER_ONEHAND_JUMPKICK);
        } else {
            play(patch, twoHand
                    ? AnimsEnderblaster.ENDERBLASTER_TWOHAND_AIRSHOOT
                    : AnimsEnderblaster.ENDERBLASTER_ONEHAND_AIRSHOOT);
        }
    }

    /** Apply the second upward impulse without adding an idle or attack delay. */
    private static void advanceEmergencyDoubleJump(EntityMaid maid, CombatState state) {
        if (state.emergencySecondJumpTicks <= 0) return;
        state.emergencySecondJumpTicks--;
        if (state.emergencySecondJumpTicks == 0) {
            Vec3 velocity = maid.getDeltaMovement();
            maid.setDeltaMovement(velocity.x, Math.max(0.0D, velocity.y) + 0.30D, velocity.z);
        }
    }

    /**
     * Short strafes use velocity rather than navigation, so attack animation
     * playback does not cancel the movement on the next server tick.
     */
    private static void maintainCombatStrafe(EntityMaid maid, LivingEntity target,
                                             CombatState state, double distance) {
        if (state.strafeTicks <= 0) {
            if (state.strafeCooldown > 0 || distance < 10.0D || distance > 36.0D) {
                maid.getNavigation().stop();
                state.navigationGoal = null;
                state.navigationCooldown = 0;
                return;
            }
            state.strafeTicks = 10;
            state.strafeCooldown = 46;
        }

        Vec3 towardTarget = target.position().subtract(maid.position());
        towardTarget = new Vec3(towardTarget.x, 0.0D, towardTarget.z);
        if (towardTarget.lengthSqr() < 1.0E-4D) {
            towardTarget = new Vec3(0.0D, 0.0D, 1.0D);
        }
        towardTarget = towardTarget.normalize();

        Vec3 side = new Vec3(-towardTarget.z, 0.0D, towardTarget.x);
        double sign = state.dodgeRight ? 1.0D : -1.0D;
        Vec3 lateral = side.scale(sign);
        AABB probe = maid.getBoundingBox().move(lateral.scale(0.55D));
        if (!maid.level().noCollision(maid, probe)) {
            lateral = lateral.scale(-1.0D);
            probe = maid.getBoundingBox().move(lateral.scale(0.55D));
        }
        if (!maid.level().noCollision(maid, probe)) {
            state.strafeTicks = 0;
            maid.getNavigation().stop();
            state.navigationGoal = null;
            return;
        }

        maid.getNavigation().stop();
        state.navigationGoal = null;
        state.navigationCooldown = 0;

        Vec3 current = maid.getDeltaMovement();
        Vec3 drift = lateral.scale(0.17D).add(towardTarget.scale(distance > IDEAL_RANGE ? 0.025D : -0.015D));
        maid.setDeltaMovement(
                current.x * 0.52D + drift.x,
                current.y,
                current.z * 0.52D + drift.z
        );
        state.strafeTicks--;
    }

    /**
     * Predict a committed melee approach. This is intentionally selective:
     * idle enemies nearby do not make the maid dodge repeatedly.
     */
    private static boolean isThreatClosingOnMaid(EntityMaid maid, LivingEntity target) {
        if (!(target instanceof Mob attacker) || attacker.getTarget() != maid) return false;

        Vec3 awayFromAttacker = maid.position().subtract(attacker.position());
        awayFromAttacker = new Vec3(awayFromAttacker.x, 0.0D, awayFromAttacker.z);
        if (awayFromAttacker.lengthSqr() < 1.0E-4D) return true;
        awayFromAttacker = awayFromAttacker.normalize();

        Vec3 relativeVelocity = attacker.getDeltaMovement().subtract(maid.getDeltaMovement());
        double closingSpeed = relativeVelocity.dot(awayFromAttacker);
        return closingSpeed > 0.035D;
    }

    /** Short, controlled lateral burst instead of a repeated parkour jump. */
    private static void performPreciseDodge(EntityMaid maid, MaidPatch<?> patch,
                                            CombatState state, boolean twoHand) {
        LivingEntity threat = patch.getTarget();
        Vec3 away = threat == null ? new Vec3(1.0D, 0.0D, 0.0D)
                : maid.position().subtract(threat.position());
        away = new Vec3(away.x, 0.0D, away.z);
        if (away.lengthSqr() < 1.0E-4D) away = new Vec3(1.0D, 0.0D, 0.0D);
        away = away.normalize();

        Vec3 side = new Vec3(-away.z, 0.0D, away.x);
        state.dodgeRight = !state.dodgeRight;
        double sign = state.dodgeRight ? 1.0D : -1.0D;

        Vec3 current = maid.getDeltaMovement();
        Vec3 lateral = side.scale(0.43D * sign).add(away.scale(0.12D));
        maid.getNavigation().stop();
        maid.setDeltaMovement(
                current.x * 0.28D + lateral.x,
                current.y,
                current.z * 0.28D + lateral.z
        );

        state.navigationGoal = null;
        state.navigationCooldown = 0;
        state.dodgeCooldown = 24;

        if (twoHand) {
            play(patch, state.dodgeRight
                    ? AnimsEnderblaster.ENDERBLASTER_TWOHAND_EVADE_RIGHT
                    : AnimsEnderblaster.ENDERBLASTER_TWOHAND_EVADE_LEFT);
        } else {
            // One-Hand has no dedicated evade-shot pair; use its native dash move
            // while keeping the same controlled lateral displacement.
            play(patch, AnimsEnderblaster.ENDERBLASTER_ONEHAND_DASH);
        }
    }

    private static void runTwoHandTactics(EntityMaid maid, MaidPatch<?> patch,
                                          LivingEntity target, CombatState state,
                                          double distance) {
        // Do not jump or vault as a routine attack choice. At close range, use
        // the grounded combo chain; evade only when a hostile is actually closing.
        if (distance <= CLOSE_COMBAT_RANGE) {
            AnimationAccessor<? extends StaticAnimation> combo =
                    switch (state.twoHandComboIndex++ % 6) {
                        case 0 -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_AUTO_1;
                        case 1 -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_AUTO_2;
                        case 2 -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_AUTO_3;
                        case 3 -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_AUTO_4;
                        case 4 -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_TISHNAW;
                        default -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_TOMAHAWK;
                    };
            play(patch, combo);
            return;
        }

        // Dash is reserved for a meaningful mid-close gap and has a moderate
        // cooldown, preventing the previous constant leap/dash behaviour.
        if (distance >= DASH_MIN_RANGE && distance <= DASH_MAX_RANGE
                && state.dashCooldown <= 0) {
            state.dashCooldown = 44;
            play(patch, AnimsEnderblaster.ENDERBLASTER_TWOHAND_PISTOLERO);
            return;
        }

        if (state.shotsSinceReload >= 8) {
            state.shotsSinceReload = 0;
            play(patch, AnimsEnderblaster.ENDERBLASTER_TWOHAND_RELOAD);
            return;
        }

        // Smooth continuous attack rotation. No extra timer is inserted after a
        // shot: the next animation starts as soon as WOM releases the current one.
        AnimationAccessor<? extends StaticAnimation> shot =
                switch (state.twoHandShotIndex++ % 8) {
                    case 0 -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_1;
                    case 1 -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_2;
                    case 2 -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_3;
                    case 3 -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_4;
                    case 4 -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_LEFT;
                    case 5 -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_RIGHT;
                    case 6 -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_LAYED_LEFT;
                    default -> AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_LAYED_RIGHT;
                };
        if (play(patch, shot)) state.shotsSinceReload++;
    }

    private static void runOneHandTactics(EntityMaid maid, MaidPatch<?> patch,
                                          LivingEntity target, CombatState state,
                                          double distance) {
        if (distance <= 4.0D) {
            AnimationAccessor<? extends StaticAnimation> combo =
                    switch (state.oneHandComboIndex++ % 6) {
                        case 0 -> AnimsEnderblaster.ENDERBLASTER_ONEHAND_AUTO_1;
                        case 1 -> AnimsEnderblaster.ENDERBLASTER_ONEHAND_AUTO_2;
                        case 2 -> AnimsEnderblaster.ENDERBLASTER_ONEHAND_AUTO_3;
                        case 3 -> AnimsEnderblaster.ENDERBLASTER_ONEHAND_AUTO_4;
                        case 4 -> AnimsEnderblaster.ENDERBLASTER_ONEHAND_DASH;
                        default -> AnimsEnderblaster.ENDERBLASTER_ONEHAND_JUMPKICK;
                    };
            play(patch, combo);
            return;
        }

        AnimationAccessor<? extends StaticAnimation> shot =
                switch (state.oneHandShotIndex++ % 7) {
                    case 0 -> AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_1;
                    case 1 -> AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_2;
                    case 2 -> AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_3;
                    case 3 -> AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_2_FORWARD;
                    case 4 -> AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_2_LEFT;
                    case 5 -> AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_2_RIGHT;
                    default -> AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_DASH;
                };
        play(patch, shot);
    }

    private static boolean isEnderBlastAnimationPlaying(Animator animator) {
        if (animator == null) return false;
        return active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_AUTO_1)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_AUTO_2)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_AUTO_3)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_AUTO_4)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_DASH)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_JUMPKICK)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_1)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_2)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_3)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_2_FORWARD)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_2_LEFT)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_2_RIGHT)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_SHOOT_DASH)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_AIRSHOOT)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_ONEHAND_RELOAD)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_TISHNAW)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_TOMAHAWK)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_AUTO_1)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_AUTO_2)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_AUTO_3)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_AUTO_4)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_1)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_2)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_3)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_4)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_EVADE_LEFT)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_EVADE_RIGHT)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_AIRSHOOT)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_PISTOLERO)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_RIGHT)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_LEFT)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_LAYED_RIGHT)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_SHOOT_LAYED_LEFT)
                || active(animator, AnimsEnderblaster.ENDERBLASTER_TWOHAND_RELOAD);
    }

    private static boolean active(Animator animator,
                                  AnimationAccessor<? extends StaticAnimation> animation) {
        return animation != null && animator.getPlayer(animation).isPresent();
    }

    private static boolean play(MaidPatch<?> patch,
                                AnimationAccessor<? extends StaticAnimation> animation) {
        if (animation == null || !animation.isPresent()) return false;
        patch.playAnimationSynchronized(animation, 0.0F);
        return true;
    }
}
