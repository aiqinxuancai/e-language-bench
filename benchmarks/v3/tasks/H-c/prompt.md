移植 C 校验和

迁移 C 函数 int check(const char *s){ int r=0; for(int i=0;s[i];i++) r=(r+(i+1)*(unsigned char)s[i])%251; return r; }。甲为不含空字符的ASCII字符串。

请提交普通程序集 解答，按以下签名实现。可自行命名局部变量，不写启动子程序。
.子程序 加权校验, 整数型, 公开
.参数 甲, 文本型

示例调用：加权校验 (“abc”)
