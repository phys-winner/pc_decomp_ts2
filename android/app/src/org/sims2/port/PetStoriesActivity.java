package org.sims2.port;

public final class PetStoriesActivity extends StoriesEntryActivity {
    @Override String editionId() { return GamePreferences.PETSTORIES; }
    @Override String nativeActivityName() { return "org.sims2.port.PetStoriesNativeActivity"; }
}
