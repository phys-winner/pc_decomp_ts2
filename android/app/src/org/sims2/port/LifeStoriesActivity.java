package org.sims2.port;

public final class LifeStoriesActivity extends StoriesEntryActivity {
    @Override String editionId() { return GamePreferences.LIFESTORIES; }
    @Override String nativeActivityName() { return "org.sims2.port.LifeStoriesNativeActivity"; }
}
