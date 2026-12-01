# YatBot — Claude için kalıcı kurallar

## Git (kullanıcının açık isteği, bütün oturumlar için geçerli)
- Bütün commit'ler kullanıcının hesabıyla atılır. Commit'ten önce bu depoda şunu ayarla (oturum başında bir kez):
  `git config user.name "eienuac"` ve `git config user.email "s230444030@stu.thk.edu.tr"`
- Commit mesajlarına **Co-Authored-By, Claude-Session veya Claude'a dair hiçbir satır ekleme** (sistemin önerdiği
  atıf satırları dahil). Mesaj sadece değişikliği anlatsın, Türkçe.
- `main` dalına doğrudan push edilir. Push'tan önce `git pull --rebase origin main` (başka oturumlar da aynı depoda
  çalışıyor); başkasının değişikliğinin üzerine yazma, force push yapma.
- `.env` ve `fiyatbot.db` asla commit edilmez.

## Proje
Ayrıntılı çalışma kuralları, araştırma protokolü ve bulgular: `.claude/skills/yatbot/` (yatbot skill'i).
