package br.com.cortalive.next;
import java.net.URI;
final class GameNavigation {
 enum Step { LEAVE_FULLSCREEN, HISTORY, STAY }
 static Step back(boolean fullscreen,String previous){
    if(fullscreen)return Step.LEAVE_FULLSCREEN;
    if(!GameOrigin.game(previous))return Step.STAY;
    try {
      String path=new URI(previous).getPath();
      return path==null || path.length()<=1?Step.STAY:Step.HISTORY;
    } catch(Exception e){return Step.STAY;}
 }
}

