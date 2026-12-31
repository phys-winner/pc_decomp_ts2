package org.sims2.port;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Color;
import android.os.Handler;
import android.os.Looper;
import android.text.InputFilter;
import android.text.InputType;
import android.view.inputmethod.EditorInfo;
import android.widget.*;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/** Registry-backed groups, original help and explicit command execution. */
final class CheatDialog {
    interface Owner {
        boolean current();
        String[] rows();
        int execute(byte[] text);
        void cancel();
        void closed();
    }
    private final Activity activity;
    private final Owner owner;
    private final Handler main=new Handler(Looper.getMainLooper());
    private List<CheatCommands.Command> commands=new ArrayList<>();
    private AlertDialog dialog;
    private boolean closed,busy;
    private int generation;
    CheatDialog(Activity activity,Owner owner){this.activity=activity;this.owner=owner;}
    private boolean current(){return !closed&&!activity.isFinishing()&&owner.current();}
    private String text(int resource){
        return activity.getString(resource);
    }
    private boolean russian(){return "ru".equals(activity.getResources().getConfiguration().getLocales().get(0).getLanguage());}
    private String[] groupNames(){return text(R.string.cheat_groups).split("\\|",-1);}
    private String title(CheatCommands.Command command){
        return command.name.equalsIgnoreCase("testingcheatsenabled")?text(R.string.cheat_developer)+" ("+command.name+")":command.title(russian());
    }
    private String help(CheatCommands.Command command){
        if(russian())return command.help(true);
        return title(command)+(command.name.equalsIgnoreCase("testingcheatsenabled")?"\n\n"+text(R.string.cheat_developer_help):"")
            +(command.help.isEmpty()?"":"\n\n"+text(R.string.cheat_original_help)+"\n"+command.help);
    }
    void show(){
        if(busy)return;
        if(!current()){close();return;}
        busy=true;int serial=++generation;
        new Thread(()->{
            String[] rows=owner.rows();
            main.post(()->{
                if(serial!=generation||!current()){close();return;}busy=false;
                if(rows==null){notice(text(R.string.cheat_registry_error));close();return;}
                commands=CheatCommands.parse(rows);groups();
            });
        },"game-cheat-registry").start();
    }
    private void notice(String message){Toast.makeText(activity,message,Toast.LENGTH_LONG).show();}
    private AlertDialog.Builder builder(String title){return new AlertDialog.Builder(activity,R.style.PortDialog)
            .setTitle(title).setNegativeButton(text(R.string.close),null);}
    private void display(AlertDialog.Builder builder){
        if(!current()){close();return;}
        AlertDialog previous=dialog,next=builder.create();dialog=next;
        if(previous!=null)previous.dismiss();
        next.setOnDismissListener(d->{if(dialog==next)close();});next.show();
        if(android.os.Build.VERSION.SDK_INT>=29)next.getWindow().getDecorView().setForceDarkAllowed(false);
    }
    private void groups(){
        String[] names=groupNames(),labels=names.clone();int[] counts=new int[names.length];
        for(CheatCommands.Command command:commands)counts[command.group()]++;
        for(int i=0;i<labels.length;i++)labels[i]+=" ("+counts[i]+")";
        display(builder(text(R.string.cheat_title)).setItems(labels,(d,which)->group(which))
                .setNeutralButton(text(R.string.cheat_console),(d,which)->console("","")));
    }
    private void group(int group){
        List<CheatCommands.Command> items=new ArrayList<>();
        for(CheatCommands.Command command:commands)if(command.group()==group)items.add(command);
        String[] labels=new String[items.size()];for(int i=0;i<labels.length;i++)labels[i]=title(items.get(i));
        display(builder(groupNames()[group]).setItems(labels,(d,which)->{
            CheatCommands.Command command=items.get(which);console(command.input,help(command));
        }).setNeutralButton(text(R.string.cheat_all_groups),(d,which)->groups()));
    }
    private void console(String initial,String originalHelp){
        AlertDialog.Builder builder=builder(text(R.string.cheat_console_title));
        LinearLayout content=new LinearLayout(builder.getContext());content.setOrientation(LinearLayout.VERTICAL);
        int padding=Math.round(16*activity.getResources().getDisplayMetrics().density);content.setPadding(padding,padding,padding,padding);
        EditText entry=new EditText(builder.getContext());entry.setTextColor(Color.BLACK);entry.setSingleLine(true);
        entry.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        entry.setImeOptions(EditorInfo.IME_ACTION_DONE|EditorInfo.IME_FLAG_NO_EXTRACT_UI);
        entry.setFilters(new InputFilter[]{new InputFilter.LengthFilter(128)});entry.setText(initial);entry.setSelection(entry.length());content.addView(entry);
        TextView help=new TextView(builder.getContext());help.setTextColor(Color.BLACK);
        help.setText(originalHelp.isEmpty()?text(R.string.cheat_console_hint):originalHelp);content.addView(help);
        ScrollView scroll=new ScrollView(builder.getContext());scroll.addView(content);
        builder.setView(scroll).setPositiveButton(text(R.string.cheat_execute),null)
                .setNeutralButton(text(R.string.cheat_all_groups),(d,which)->groups());
        display(builder);final AlertDialog shown=dialog;if(shown==null)return;
        shown.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            if(busy||!current())return;String command=entry.getText().toString().trim();
            if(command.isEmpty()||command.indexOf('\0')>=0||command.indexOf('\n')>=0||command.indexOf('\r')>=0){entry.setError(text(R.string.invalid_text));return;}
            busy=true;shown.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(false);int serial=++generation;
            new Thread(()->{
                int status=owner.execute(command.getBytes(StandardCharsets.UTF_8));
                main.post(()->{
                    if(serial!=generation)return;busy=false;
                    notice(status==2?text(R.string.cheat_command_sent)
                            :text(R.string.cheat_command_rejected));
                    if(!current()){close();return;}
                    if(dialog==shown)shown.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(true);
                });
            },"game-cheat-execute").start();
        });
        entry.setOnEditorActionListener((v,action,event)->{
            if(action!=EditorInfo.IME_ACTION_DONE)return false;
            if(dialog==shown)shown.getButton(AlertDialog.BUTTON_POSITIVE).performClick();return true;
        });
    }
    void close(){
        if(closed)return;closed=true;++generation;owner.cancel();
        AlertDialog previous=dialog;dialog=null;if(previous!=null)previous.dismiss();owner.closed();
    }
}
