package org.sims2.port;

import android.graphics.Color;
import android.text.InputFilter;
import android.text.InputType;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;

/** The Android editor of an original text field, with the field's own limits (s2_text_limit in android/host/stories_text.c). */
final class FieldEditor {
    /** S2_TEXT_BYTES and S2_TEXT_MULTILINE. */
    static final int MAX_BYTES=4096;
    private static final int MULTILINE=0x10000;
    private FieldEditor(){}
    static void prepare(EditText field,int limit,String text){
        field.setTextColor(Color.BLACK);
        field.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        field.setImeOptions(EditorInfo.IME_ACTION_DONE|EditorInfo.IME_FLAG_NO_EXTRACT_UI);
        // A description: several lines to read, while Enter stays "done" - the keyboard covers the dialog's buttons.
        if((limit&MULTILINE)!=0){field.setHorizontallyScrolling(false);field.setMaxLines(3);}
        field.setText(text);field.setSelection(field.length());
        // Set after the text: a longer original value stays whole and can only be shortened.
        field.setFilters(new InputFilter[]{new InputFilter.LengthFilter(Math.max(1,limit&0xFFFF))});
    }
    static byte[] bytes(String text){
        byte[] bytes=text.getBytes(java.nio.charset.StandardCharsets.UTF_8);
        return bytes.length>MAX_BYTES||text.indexOf('\0')>=0?null:bytes;
    }
}
