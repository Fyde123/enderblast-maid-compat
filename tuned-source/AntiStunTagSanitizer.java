package com.fyde.eftlmwomcompat;

import net.minecraft.world.entity.LivingEntity;
import net.minecraftforge.event.entity.living.LivingEvent;
import net.minecraftforge.eventbus.api.EventPriority;
import net.minecraftforge.eventbus.api.SubscribeEvent;
import net.minecraftforge.fml.common.Mod;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;

/**
 * Removes malformed WOM anti-stun tags before WOM/Epic Fight process a
 * LivingTickEvent. WOM parses the first two values after "anti_stunlock:"
 * as floats during attack collision handling; an empty value can crash the
 * server with NumberFormatException.
 *
 * Valid tags are left untouched. Only tags that WOM could not safely parse
 * are removed.
 */
@Mod.EventBusSubscriber(
        modid = "ef_tlm_wom_compat",
        bus = Mod.EventBusSubscriber.Bus.FORGE
)
public final class AntiStunTagSanitizer {
    private static final String TAG_PREFIX = "anti_stunlock:";

    private AntiStunTagSanitizer() {
    }

    @SubscribeEvent(priority = EventPriority.HIGHEST)
    public static void onLivingTick(LivingEvent.LivingTickEvent event) {
        LivingEntity entity = event.getEntity();
        if (entity.level().isClientSide) {
            return;
        }

        Set<String> tags = entity.getTags();
        if (tags.isEmpty()) {
            return;
        }

        List<String> malformedTags = null;

        // WOM checks contains("anti_stunlock:") and then splits the entire
        // tag from the beginning. A prefixed/suffixed foreign tag would
        // therefore also be unsafe for WOM's parser.
        for (String tag : tags) {
            if (tag.contains(TAG_PREFIX) && !isValidWomTag(tag)) {
                if (malformedTags == null) {
                    malformedTags = new ArrayList<>();
                }
                malformedTags.add(tag);
            }
        }

        // Do not mutate the entity's tag set while iterating over it.
        if (malformedTags != null) {
            for (String tag : malformedTags) {
                entity.removeTag(tag);
            }
        }
    }

    private static boolean isValidWomTag(String tag) {
        if (!tag.startsWith(TAG_PREFIX)) {
            return false;
        }

        // Keep trailing empty fields: split(":") without a negative limit
        // would hide the exact empty-field condition present in the crash.
        String[] fields = tag.split(":", -1);
        if (fields.length < 3 || !"anti_stunlock".equals(fields[0])) {
            return false;
        }

        // WOM parses both the multiplier and tick count as floats.
        if (!isFiniteFloat(fields[1]) || !isFiniteFloat(fields[2])) {
            return false;
        }

        // When WOM stores animation history, it later reads both halves of
        // field 4 using split("-")[0] and split("-")[1].
        if (fields.length > 3) {
            String[] animationPhase = fields[3].split("-", -1);
            if (animationPhase.length < 2
                    || animationPhase[0].isEmpty()
                    || animationPhase[1].isEmpty()) {
                return false;
            }
        }

        return true;
    }

    private static boolean isFiniteFloat(String value) {
        if (value == null || value.isEmpty()) {
            return false;
        }

        try {
            return Float.isFinite(Float.parseFloat(value));
        } catch (NumberFormatException ignored) {
            return false;
        }
    }
}
