package port.launcher;

import java.util.ArrayList;
import java.util.List;

/** Shared selection mapping for both save-transfer dialogs. */
final class SaveChoices {
    private SaveChoices() { }
    static <T> List<T> selected(List<T> choices, boolean[] checked) {
        if (choices == null || checked == null || choices.size() != checked.length)
            throw new IllegalArgumentException("Invalid save selection");
        List<T> result = new ArrayList<>();
        for (int i = 0; i < checked.length; ++i) if (checked[i]) result.add(choices.get(i));
        return result;
    }
    static boolean any(boolean[] checked) {
        for (boolean value : checked) if (value) return true;
        return false;
    }
}
