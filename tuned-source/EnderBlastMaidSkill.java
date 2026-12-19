package com.fyde.eftlmwomcompat;

import com.github.tartaricacid.touhoulittlemaid.api.event.MaidTickEvent;
import com.github.tartaricacid.touhoulittlemaid.entity.passive.EntityMaid;
import net.EFTLM.EF.Capability.MaidPatch;
import net.EFTLM.EF.Skill.MaidSkillBuilder;
import net.EFTLM.EF.Skill.WeaponInnate.WeaponInnateSkill;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.Mob;
import net.minecraft.world.entity.ai.behavior.EntityTracker;
import net.minecraft.world.entity.ai.memory.MemoryModuleType;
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
import yesman.epicfight.api.animation.AnimationPlayer;
import yesman.epicfight.api.animation.AnimationManager.AnimationAccessor;
import yesman.epicfight.api.animation.types.AttackAnimation;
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
    // TLM's CORE follow-owner task derives its teleport threshold from this radius:
    // teleport starts at roughly restrictRadius + 2 blocks.
    private static final int COMBAT_OWNER_FOLLOW_RADIUS = 1024;
    private static final double INCOMING_THREAT_RANGE = 5.6D;
    private static final double MAX_TARGET_LEASH_DISTANCE = 80.0D;
    private static final double MAX_OWNER_COMBAT_DISTANCE = 96.0D;
    private static final double OWNER_RETURN_DISTANCE_FLOOR = 3.0D;
    private static final double TALL_TARGET_MIN_HEIGHT = 1.95D;
    private static final double TALL_TARGET_MIN_RANGE = 2.0D;
    private static final double TALL_TARGET_MAX_RANGE = 11.5D;

    private static final Map<EntityMaid, CombatState> STATES = new WeakHashMap<>();

    private static final class CombatState {
        private int targetScanCooldown;
        private int navigationCooldown;
        private int strafeCooldown;
        private int dashCooldown;
        private int dodgeCooldown;
        private int emergencyJumpCooldown;
        private int emergencySecondJumpTicks;
        private int emergencyThirdJumpTicks;
        private int tallTargetJumpCooldown;
        private int tallTargetSecondJumpTicks;
        private int stuckTicks;
        private int strafeTicks;
        private int oneHandShotIndex;
        private int oneHandComboIndex;
        private int twoHandShotIndex;
        private int twoHandComboIndex;
        private boolean dodgeRight = true;
        private boolean hadCombatTarget;
        private boolean ownerFollowSuppressed;
        private BlockPos originalRestrictCenter;
        private float originalRestrictRadius;
        private LivingEntity lastTarget;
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
            CombatState oldState = STATES.get(maid);
            if (oldState != null && oldState.ownerFollowSuppressed) {
                tickCooldowns(oldState);
                if (returnToOwner(maid, oldState)) return;
                STATES.remove(maid);
                restoreOwnerFollow(maid, oldState);
            } else {
                STATES.remove(maid);
                restoreOwnerFollow(maid, oldState);
            }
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
            if (returnToOwner(maid, state)) return;
            restoreOwnerFollow(maid, state);
            return;
        }
        state.hadCombatTarget = true;
        suppressOwnerFollow(maid, state);

        maid.getLookControl().setLookAt(target, 30.0F, 30.0F);

        double distanceSqr = maid.distanceToSqr(target);
        double distance = Math.sqrt(distanceSqr);
        boolean clearShot = hasClearBlockLine(maid, target);
        boolean inWater = maid.isInWaterOrBubble();
        boolean twoHand = patch.getHoldingItemStyle() == CapabilityItem.Styles.TWO_HAND;

        // Continue both the emergency escape jump and the second impulse of a
        // tall-target aerial attack while WOM animations are playing.
        advanceEmergencyDoubleJump(maid, state);
        advanceTallTargetDoubleJump(maid, state);

        // Check every nearby hostile, not only the current attack target. Mobs
        // often stop moving during their wind-up, so a swing/facing check is
        // combined with approach velocity.
        LivingEntity incomingThreat = findIncomingThreat(maid);
        if (incomingThreat != null && state.dodgeCooldown <= 0) {
            performPreciseDodge(maid, patch, state, twoHand, incomingThreat);
            return;
        }

        // Detect a genuine navigation stall, not ordinary stationary firing.
        // Emergency double-jump is reserved for being trapped in water, pressed
        // against a block, or failing to make progress while a path is required.
        boolean needsReposition = !clearShot || distance > ATTACK_RANGE;
        if (updateStuckTracker(maid, state, needsReposition)) {
            boolean trappedInWater = inWater && state.stuckTicks >= 7;
            boolean pinnedByBlock = maid.horizontalCollision && state.stuckTicks >= 2;
            boolean pathStalled = state.stuckTicks >= 8;
            if (state.emergencyJumpCooldown <= 0
                    && hasClimbHeadroom(maid)
                    && (trappedInWater || pinnedByBlock || pathStalled)) {
                performEmergencyDoubleJump(maid, patch, target, state, twoHand, distance, inWater, clearShot);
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

        // Tall enemies trigger the weapon's dedicated jump-attack animation.
        // Only start it at a sensible approach distance, from the ground, and
        // when there is enough headroom for the double-jump arc.
        boolean attackAnimationCanTransition = !isEnderBlastAnimationPlaying(patch.getAnimator())
                || isAttackContactFinished(patch.getAnimator());
        if (attackAnimationCanTransition && shouldUseTallTargetJump(maid, target, state, distance)) {
            if (performTallTargetAerialAttack(maid, patch, target, state, twoHand)) {
                return;
            }
        }

        // Chain the next attack immediately after the final hit/contact window,
        // rather than waiting through a long, harmless recovery tail. Animations
        // without an AttackAnimation phase still finish normally.
        Animator animator = patch.getAnimator();
        if (isEnderBlastAnimationPlaying(animator)) {
            if (isAttackContactFinished(animator)) {
                if (twoHand) {
                    runTwoHandTactics(maid, patch, target, state, distance);
                } else {
                    runOneHandTactics(maid, patch, target, state, distance);
                }
            }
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
        if (state.tallTargetJumpCooldown > 0) state.tallTargetJumpCooldown--;
    }

    private static boolean isTargetWithinCombatLeash(EntityMaid maid, LivingEntity target) {
        return target != null && target.isAlive() && !target.isRemoved()
                && maid.distanceToSqr(target) <= MAX_TARGET_LEASH_DISTANCE * MAX_TARGET_LEASH_DISTANCE;
    }

    private static LivingEntity resolveTarget(EntityMaid maid, MaidPatch<?> patch, CombatState state) {
        LivingEntity owner = maid.getOwner();
        if (owner != null && owner.level() == maid.level()
                && maid.distanceToSqr(owner) > MAX_OWNER_COMBAT_DISTANCE * MAX_OWNER_COMBAT_DISTANCE) {
            maid.setTarget(null);
            state.lastTarget = null;
            state.targetScanCooldown = 10;
            return null;
        }

        LivingEntity current = patch.getTarget();
        if (current != null && (!isTargetWithinCombatLeash(maid, current)
                || current == maid || maid.isAlliedTo(current))) {
            maid.setTarget(null);
            current = null;
            state.lastTarget = null;
            state.targetScanCooldown = 0;
        }

        // Keep the current enemy locked even if the Brain briefly clears its
        // ATTACK_TARGET while refreshing other memories. Drop it only when dead,
        // removed, allied, or genuinely outside the combat leash.
        if (current == null && state.lastTarget != null) {
            LivingEntity remembered = state.lastTarget;
            if (isTargetWithinCombatLeash(maid, remembered) && !maid.isAlliedTo(remembered)) {
                maid.setTarget(remembered);
                current = remembered;
            } else {
                state.lastTarget = null;
                state.targetScanCooldown = 0;
            }
        }
        if (current != null) {
            state.lastTarget = current;
            return current;
        }
        if (state.targetScanCooldown > 0) return null;

        // Scan again almost immediately after a kill so a nearby mob is engaged
        // without a visible 10-tick idle gap.
        state.targetScanCooldown = 2;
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
            double score = distance + (hasClearBlockLine(maid, candidate) ? 0.0D : 100.0D);
            if (score < bestScore) {
                best = candidate;
                bestScore = score;
            }
        }
        if (best != null) {
            maid.setTarget(best);
            state.lastTarget = best;
            return best;
        }
        return null;
    }

    /**
     * A collider-only ray deliberately ignores water, bubble columns and other
     * fluids. That lets the original EnderBullet attacks work while submerged,
     * without allowing shots through actual solid walls.
     */
    /**
     * Suppress TLM's independent CORE follow-owner teleport while a combat
     * target is active. TLM computes its teleport threshold from restrictRadius
     * even when home mode is off, so a temporary large radius keeps its own
     * follow task from stealing movement or teleporting away mid-fight.
     */
    private static void suppressOwnerFollow(EntityMaid maid, CombatState state) {
        if (!state.ownerFollowSuppressed) {
            state.originalRestrictCenter = maid.getRestrictCenter();
            state.originalRestrictRadius = maid.getRestrictRadius();
            state.ownerFollowSuppressed = true;
        }

        if (Math.abs(maid.getRestrictRadius() - COMBAT_OWNER_FOLLOW_RADIUS) > 0.5D) {
            maid.restrictTo(maid.getRestrictCenter(), COMBAT_OWNER_FOLLOW_RADIUS);
        }

        LivingEntity owner = maid.getOwner();
        // TLM has a separate emergency teleport when it marks a maid as going
        // to breathe. Preserve its existing air-seeking WALK_TARGET, but clear
        // the teleport flag during combat so owner-follow cannot pull the maid
        // away from the active fight.
        if (owner != null && !owner.isUnderWater()
                && maid.getSwimManager().isGoingToBreath()) {
            maid.getSwimManager().setGoingToBreath(false);
        }
        if (owner != null) {
            maid.getBrain().getMemory(MemoryModuleType.WALK_TARGET).ifPresent(walkTarget -> {
                if (walkTarget.getTarget() instanceof EntityTracker tracker
                        && tracker.getEntity().equals(owner)) {
                    maid.getBrain().eraseMemory(MemoryModuleType.WALK_TARGET);
                    maid.getNavigation().stop();
                    state.navigationGoal = null;
                    state.navigationCooldown = 0;
                }
            });
        }
    }

    private static void restoreOwnerFollow(EntityMaid maid, CombatState state) {
        if (state == null || !state.ownerFollowSuppressed) return;
        BlockPos center = state.originalRestrictCenter != null
                ? state.originalRestrictCenter : maid.blockPosition();
        maid.restrictTo(center, Math.max(0, Math.round(state.originalRestrictRadius)));
        state.ownerFollowSuppressed = false;
        state.originalRestrictCenter = null;
        state.originalRestrictRadius = 0.0F;
    }

    /** Walk home after combat; only restore the normal follow radius when close enough. */
    private static boolean returnToOwner(EntityMaid maid, CombatState state) {
        if (state == null || !state.ownerFollowSuppressed) return false;
        LivingEntity owner = maid.getOwner();
        if (owner == null || owner.level() != maid.level()) {
            restoreOwnerFollow(maid, state);
            return false;
        }

        double safeDistance = Math.max(
                OWNER_RETURN_DISTANCE_FLOOR,
                state.originalRestrictRadius + 1.0D
        );
        if (maid.distanceToSqr(owner) <= safeDistance * safeDistance) {
            maid.getNavigation().stop();
            state.navigationGoal = null;
            state.navigationCooldown = 0;
            restoreOwnerFollow(maid, state);
            return false;
        }

        suppressOwnerFollow(maid, state);
        navigateTo(maid, owner.position(), state, NAVIGATION_SPEED, 12);
        return true;
    }

    private static boolean hasClearBlockLine(EntityMaid maid, LivingEntity target) {
        return hasClearRayToTarget(maid, maid.getEyePosition(), target);
    }

    /** Require a clear block-only ray to both the target's body and eye line. */
    private static boolean hasClearRayToTarget(EntityMaid maid, Vec3 from, LivingEntity target) {
        Vec3 body = target.getBoundingBox().getCenter();
        Vec3 eyes = target.getEyePosition();
        return isClearBlockRay(maid, from, body) && isClearBlockRay(maid, from, eyes);
    }

    private static boolean isClearBlockRay(EntityMaid maid, Vec3 from, Vec3 to) {
        ClipContext context = new ClipContext(
                from, to,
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
            // Move around the obstruction without pathing into the mob's own
            // block space. Never use the target's exact position as a fallback.
            goal = findReachableApproachPoint(maid, target);
        }
        if (goal == null) {
            if (maid.getNavigation().isDone()) {
                state.navigationGoal = null;
                state.navigationCooldown = 6;
            }
            return;
        }
        navigateTo(maid, goal, state, inWater ? 1.05D : NAVIGATION_SPEED, 12);
    }

    /**
     * Search around the target at ground level and several elevated levels.
     * The wider angular sampling helps find a lane around trunks and canopies;
     * elevated candidates let TLM's pathfinder select a route onto nearby ledges.
     */
    private static Vec3 findReachableFiringAngle(EntityMaid maid, LivingEntity target,
                                                 boolean inWater) {
        double[] radii = inWater
                ? new double[]{7.0D, 11.0D, 16.0D, 22.0D}
                : new double[]{8.0D, 12.0D, 17.0D, 23.0D};
        double[] heightOffsets = new double[]{0.0D, 3.0D, 6.0D};

        for (double radius : radii) {
            Vec3 best = null;
            double bestScore = Double.MAX_VALUE;
            for (int step = 0; step < 12; step++) {
                double angle = (Math.PI * 2.0D * step) / 12.0D;
                double x = target.getX() + Math.cos(angle) * radius;
                double z = target.getZ() + Math.sin(angle) * radius;
                for (double heightOffset : heightOffsets) {
                    double y = target.getY() + heightOffset;
                    Vec3 candidateEye = new Vec3(
                            x, y + Math.max(1.1D, maid.getBbHeight() * 0.78D), z
                    );
                    if (!hasClearRayToTarget(maid, candidateEye, target)) continue;

                    BlockPos feet = BlockPos.containing(x, y, z);
                    if (!maid.canPathReach(feet)) continue;
                    AABB candidateBox = maid.getBoundingBox().move(
                            x - maid.getX(), y - maid.getY(), z - maid.getZ()
                    );
                    if (!maid.level().noCollision(maid, candidateBox)) continue;

                    double score = maid.distanceToSqr(x, y, z) + heightOffset * 1.5D;
                    if (score < bestScore) {
                        bestScore = score;
                        best = new Vec3(x, y, z);
                    }
                }
            }
            if (best != null) return best;
        }
        return null;
    }

    /** A safe intermediate point near the target when no firing lane exists yet. */
    private static Vec3 findReachableApproachPoint(EntityMaid maid, LivingEntity target) {
        double[] radii = new double[]{4.0D, 7.0D, 10.0D, 14.0D};
        double[] heightOffsets = new double[]{0.0D, 2.0D};

        for (double radius : radii) {
            Vec3 best = null;
            double bestDistance = Double.MAX_VALUE;
            for (int step = 0; step < 8; step++) {
                double angle = (Math.PI * 2.0D * step) / 8.0D;
                double x = target.getX() + Math.cos(angle) * radius;
                double z = target.getZ() + Math.sin(angle) * radius;
                for (double heightOffset : heightOffsets) {
                    double y = target.getY() + heightOffset;
                    BlockPos feet = BlockPos.containing(x, y, z);
                    if (!maid.canPathReach(feet)) continue;
                    AABB candidateBox = maid.getBoundingBox().move(
                            x - maid.getX(), y - maid.getY(), z - maid.getZ()
                    );
                    if (!maid.level().noCollision(maid, candidateBox)) continue;
                    double score = maid.distanceToSqr(x, y, z) + heightOffset * 2.0D;
                    if (score < bestDistance) {
                        bestDistance = score;
                        best = new Vec3(x, y, z);
                    }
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
        double dy = current.y - state.lastPosition.y;
        double dz = current.z - state.lastPosition.z;
        double horizontalProgressSqr = dx * dx + dz * dz;
        state.lastPosition = current;

        if (!needsReposition) {
            state.stuckTicks = 0;
            return false;
        }

        if (horizontalProgressSqr < 0.0016D && Math.abs(dy) < 0.04D) {
            state.stuckTicks++;
        } else {
            state.stuckTicks = 0;
        }
        return true;
    }

    /**
     * A three-stage emergency climb is not part of normal combat rotation:
     * it only triggers after water/block/path-stall detection. If the shot is
     * obstructed, the maid climbs without starting an attack into the wall.
     */
    private static void performEmergencyDoubleJump(EntityMaid maid, MaidPatch<?> patch,
                                                   LivingEntity target, CombatState state,
                                                   boolean twoHand, double distance,
                                                   boolean inWater, boolean clearShot) {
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

        double forwardStrength = distance <= 6.0D ? 0.26D : 0.16D;
        Vec3 horizontalBurst = lateral.scale(0.27D).add(towardTarget.scale(forwardStrength));
        Vec3 current = maid.getDeltaMovement();

        maid.getNavigation().stop();
        state.navigationGoal = null;
        state.navigationCooldown = 0;
        state.stuckTicks = 0;
        state.strafeTicks = 0;
        state.emergencyJumpCooldown = 64;
        state.emergencySecondJumpTicks = 3;
        state.emergencyThirdJumpTicks = 6;

        maid.setDeltaMovement(
                current.x * 0.20D + horizontalBurst.x,
                Math.max(current.y, inWater ? 0.46D : 0.52D),
                current.z * 0.20D + horizontalBurst.z
        );
        maid.getLookControl().setLookAt(target, 30.0F, 30.0F);

        // Climb first when a block blocks line of sight. Do not fire an
        // airborne shot into the obstruction that the maid is trying to climb.
        if (!clearShot) return;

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

    /**
     * Height-based target classifier. TLM maids are about 1.5 blocks tall;
     * this threshold catches noticeably taller hostile mobs (for example
     * skeleton-sized and larger) without treating normal-height mobs as tall.
     */
    private static boolean isTallTarget(EntityMaid maid, LivingEntity target) {
        double threshold = Math.max(TALL_TARGET_MIN_HEIGHT, maid.getBbHeight() + 0.40D);
        return target.getBbHeight() >= threshold;
    }

    private static boolean hasAerialHeadroom(EntityMaid maid) {
        AABB jumpSpace = maid.getBoundingBox()
                .expandTowards(0.0D, 2.15D, 0.0D)
                .inflate(0.08D, 0.0D, 0.08D);
        return maid.level().noCollision(maid, jumpSpace);
    }

    private static boolean shouldUseTallTargetJump(EntityMaid maid, LivingEntity target,
                                                   CombatState state, double distance) {
        return state.tallTargetJumpCooldown <= 0
                && state.tallTargetSecondJumpTicks <= 0
                && state.emergencySecondJumpTicks <= 0
                && maid.onGround()
                && isTallTarget(maid, target)
                && distance >= TALL_TARGET_MIN_RANGE
                && distance <= TALL_TARGET_MAX_RANGE
                && hasAerialHeadroom(maid);
    }

    /**
     * Launches a two-stage leap directly into WOM's native jump attack.
     * Two-Hand uses Tishnaw (the Ender Blaster two-handed jump attack);
     * One-Hand uses its native jump-kick. The forward impulse carries the maid
     * through the target's space while the animation supplies the attack hitbox.
     */
    private static boolean performTallTargetAerialAttack(EntityMaid maid, MaidPatch<?> patch,
                                                         LivingEntity target, CombatState state,
                                                         boolean twoHand) {
        AnimationAccessor<? extends StaticAnimation> jumpAttack = twoHand
                ? AnimsEnderblaster.ENDERBLASTER_TWOHAND_TISHNAW
                : AnimsEnderblaster.ENDERBLASTER_ONEHAND_JUMPKICK;

        if (jumpAttack == null || !jumpAttack.isPresent()) return false;

        Vec3 towardTarget = target.position().subtract(maid.position());
        towardTarget = new Vec3(towardTarget.x, 0.0D, towardTarget.z);
        if (towardTarget.lengthSqr() < 1.0E-4D) return false;
        towardTarget = towardTarget.normalize();

        // Start the native WOM move first; no separate wind-up or wait is added.
        if (!play(patch, jumpAttack)) return false;

        Vec3 current = maid.getDeltaMovement();
        double forwardLaunch = twoHand ? 0.46D : 0.38D;
        maid.getNavigation().stop();
        maid.setDeltaMovement(
                current.x * 0.12D + towardTarget.x * forwardLaunch,
                Math.max(0.48D, current.y),
                current.z * 0.12D + towardTarget.z * forwardLaunch
        );

        state.navigationGoal = null;
        state.navigationCooldown = 0;
        state.strafeTicks = 0;
        state.tallTargetJumpCooldown = 52;
        state.tallTargetSecondJumpTicks = 3;
        state.dodgeRight = maid.getRandom().nextBoolean();
        maid.getLookControl().setLookAt(target, 30.0F, 30.0F);
        return true;
    }

    /** The second jump impulse is timed inside the active aerial attack. */
    private static void advanceTallTargetDoubleJump(EntityMaid maid, CombatState state) {
        if (state.tallTargetSecondJumpTicks <= 0) return;
        state.tallTargetSecondJumpTicks--;
        if (state.tallTargetSecondJumpTicks == 0) {
            Vec3 velocity = maid.getDeltaMovement();
            maid.setDeltaMovement(
                    velocity.x,
                    Math.max(0.0D, velocity.y) + 0.28D,
                    velocity.z
            );
        }
    }

    /** Apply the second upward impulse without adding an idle or attack delay. */
    private static void advanceEmergencyDoubleJump(EntityMaid maid, CombatState state) {
        if (state.emergencySecondJumpTicks > 0) {
            state.emergencySecondJumpTicks--;
            if (state.emergencySecondJumpTicks == 0) {
                Vec3 velocity = maid.getDeltaMovement();
                maid.setDeltaMovement(velocity.x, Math.max(0.0D, velocity.y) + 0.30D, velocity.z);
            }
        }
        if (state.emergencyThirdJumpTicks > 0) {
            state.emergencyThirdJumpTicks--;
            if (state.emergencyThirdJumpTicks == 0) {
                Vec3 velocity = maid.getDeltaMovement();
                maid.setDeltaMovement(velocity.x, Math.max(0.0D, velocity.y) + 0.24D, velocity.z);
            }
        }
    }

    /** Avoid launching a multi-stage climb into a low ceiling. */
    private static boolean hasClimbHeadroom(EntityMaid maid) {
        AABB jumpSpace = maid.getBoundingBox()
                .expandTowards(0.0D, 2.35D, 0.0D)
                .inflate(0.06D, 0.0D, 0.06D);
        return maid.level().noCollision(maid, jumpSpace);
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
     * Find the nearest hostile mob that is actually committed to attacking the
     * maid. Swing progress catches stationary wind-ups; velocity and facing
     * catch contact-style enemies that do not animate a conventional swing.
     */
    private static LivingEntity findIncomingThreat(EntityMaid maid) {
        AABB area = maid.getBoundingBox().inflate(INCOMING_THREAT_RANGE, 3.0D, INCOMING_THREAT_RANGE);
        List<Mob> attackers = maid.level().getEntitiesOfClass(
                Mob.class, area,
                mob -> mob.isAlive() && !mob.isRemoved()
                        && mob.getTarget() == maid && !maid.isAlliedTo(mob)
        );

        Mob best = null;
        double bestScore = Double.MAX_VALUE;
        for (Mob attacker : attackers) {
            double distanceSqr = maid.distanceToSqr(attacker);
            if (distanceSqr > INCOMING_THREAT_RANGE * INCOMING_THREAT_RANGE) continue;

            Vec3 toMaid = maid.position().subtract(attacker.position());
            toMaid = new Vec3(toMaid.x, 0.0D, toMaid.z);
            if (toMaid.lengthSqr() < 1.0E-4D) toMaid = new Vec3(1.0D, 0.0D, 0.0D);
            toMaid = toMaid.normalize();

            Vec3 attackerLook = attacker.getLookAngle();
            Vec3 flatLook = new Vec3(attackerLook.x, 0.0D, attackerLook.z);
            double facing = flatLook.lengthSqr() < 1.0E-4D
                    ? 0.0D : flatLook.normalize().dot(toMaid);

            Vec3 relativeVelocity = attacker.getDeltaMovement().subtract(maid.getDeltaMovement());
            double closingSpeed = relativeVelocity.dot(toMaid);
            boolean swinging = attacker.getAttackAnim(0.0F) > 0.12F;

            boolean imminent = swinging
                    || (closingSpeed > 0.015D && facing > -0.15D)
                    || (distanceSqr <= 9.0D && facing > 0.25D);
            if (!imminent) continue;

            double score = Math.sqrt(distanceSqr)
                    - (swinging ? 1.25D : 0.0D)
                    - Math.max(0.0D, closingSpeed) * 1.5D;
            if (score < bestScore) {
                best = attacker;
                bestScore = score;
            }
        }
        return best;
    }

    /** Collision-aware lateral burst, with a small retreat from the attacker. */
    private static void performPreciseDodge(EntityMaid maid, MaidPatch<?> patch,
                                            CombatState state, boolean twoHand,
                                            LivingEntity threat) {
        Vec3 away = maid.position().subtract(threat.position());
        away = new Vec3(away.x, 0.0D, away.z);
        if (away.lengthSqr() < 1.0E-4D) away = new Vec3(1.0D, 0.0D, 0.0D);
        away = away.normalize();

        Vec3 side = new Vec3(-away.z, 0.0D, away.x);
        Vec3 leftProbe = side.scale(0.85D);
        Vec3 rightProbe = side.scale(-0.85D);
        boolean leftClear = maid.level().noCollision(maid, maid.getBoundingBox().move(leftProbe));
        boolean rightClear = maid.level().noCollision(maid, maid.getBoundingBox().move(rightProbe));

        Vec3 lateral;
        if (leftClear && rightClear) {
            state.dodgeRight = !state.dodgeRight;
            lateral = side.scale(state.dodgeRight ? -1.0D : 1.0D);
        } else if (leftClear) {
            state.dodgeRight = false;
            lateral = side;
        } else if (rightClear) {
            state.dodgeRight = true;
            lateral = side.scale(-1.0D);
        } else {
            // If both sides are blocked, move directly out of the hit path.
            lateral = away;
        }

        double distance = maid.distanceTo(threat);
        double lateralStrength = distance < 2.6D ? 0.72D : 0.58D;
        Vec3 burst = lateral.scale(lateralStrength).add(away.scale(0.18D));
        Vec3 current = maid.getDeltaMovement();

        maid.getNavigation().stop();
        maid.setDeltaMovement(
                current.x * 0.16D + burst.x,
                current.y,
                current.z * 0.16D + burst.z
        );
        state.navigationGoal = null;
        state.navigationCooldown = 0;
        state.strafeTicks = 0;
        state.dodgeCooldown = 11;
        maid.getLookControl().setLookAt(threat, 30.0F, 30.0F);

        if (twoHand) {
            play(patch, state.dodgeRight
                    ? AnimsEnderblaster.ENDERBLASTER_TWOHAND_EVADE_RIGHT
                    : AnimsEnderblaster.ENDERBLASTER_TWOHAND_EVADE_LEFT);
        } else {
            play(patch, AnimsEnderblaster.ENDERBLASTER_ONEHAND_DASH);
        }
    }

    /**
     * Attack animations define a final contact timestamp followed by a longer
     * recovery tail. Once the last contact window has passed, it is safe to
     * transition directly to the next Ender Blaster move.
     */
    private static boolean isAttackContactFinished(Animator animator) {
        if (animator == null) return false;
        AnimationPlayer player = animator.getPlayerFor(null);
        if (player == null || player.isEnd()) return true;

        StaticAnimation current = player.getRealAnimation().get();
        if (!(current instanceof AttackAnimation attack) || attack.phases.length == 0) {
            return false;
        }

        AttackAnimation.Phase finalPhase = attack.phases[attack.phases.length - 1];
        return player.getElapsedTime() >= finalPhase.contact;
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
        play(patch, shot);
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
