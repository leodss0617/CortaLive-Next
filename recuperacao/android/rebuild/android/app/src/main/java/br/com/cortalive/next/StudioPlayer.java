package br.com.cortalive.next;

final class StudioPlayer {
    private StudioPlayer() {}
    static String url(String kind,String id) {
        if(id==null || id.length()>14) return null;
        if("apple".equals(kind) && id.matches("[0-9]{6,14}"))
            return "https://embed.music.apple.com/br/song/"+id;
        if("youtube".equals(kind) && id.matches("[A-Za-z0-9_-]{11}"))
            return "https://www.youtube.com/embed/"+id+"?playsinline=1";
        return null;
    }
}
