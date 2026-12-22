using System;
using System.IO;
using System.Linq;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace BridgeSetup {
    internal class Window : Form {
        readonly Color Ink=Color.FromArgb(26,42,56), Muted=Color.FromArgb(80,98,116),
            Teal=Color.FromArgb(2,119,104), Mint=Color.FromArgb(104,236,200),
            Paper=Color.FromArgb(242,246,249), Rule=Color.FromArgb(211,222,230);
        readonly ToolTip hints=new ToolTip{AutoPopDelay=15000,InitialDelay=400};
        readonly CheckBox[] enable=new CheckBox[6];
        readonly ComboBox[] folders=new ComboBox[6];
        readonly string[] blank={"选择 Blender 版本目录","选择 Max 语言配置目录","选择 Maya 用户目录","选择含 Assets 的项目根目录","选择含 .uproject 的项目根目录","选择含 project.godot 的项目根目录"};
        Button submit,remove;
        readonly Label[] states=new Label[6];
        readonly Timer debounce=new Timer{Interval=350};
        Label foot;
        float scale;
        int S(int n){return (int)Math.Round(n*scale);}
        Font F(int n,bool bold=false){return new Font("Microsoft YaHei UI",n*scale,bold?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Pixel);}
        void Place(Control control,int x,int y,int w,int h) {
            control.SetBounds(S(x),S(y),S(w),S(h));
            Controls.Add(control);
        }
        Label Txt(string text,int x,int y,int w,int h,int size,Color color,bool bold=false) {
            Label label=new Label{Text=text,Font=F(size,bold),ForeColor=color,BackColor=Color.Transparent,
                TextAlign=ContentAlignment.MiddleLeft,UseMnemonic=false};
            Place(label,x,y,w,h);
            return label;
        }
        Button ActionButton(string text,int x,int y,int w,int h,bool primary) {
            var b=new Button{Text=text,Font=F(primary?15:13,primary),FlatStyle=FlatStyle.Flat,
                ForeColor=primary?Color.White:Teal,BackColor=primary?Teal:Color.White,Cursor=Cursors.Hand};
            b.FlatAppearance.BorderColor=Rule;
            b.FlatAppearance.BorderSize=primary?0:1;
            b.FlatAppearance.MouseOverBackColor=primary?Color.FromArgb(1,98,88):Color.FromArgb(227,249,244);
            Place(b,x,y,w,h);
            return b;
        }

        internal Window() {
            using(var g=CreateGraphics()) {
                var screen=Screen.FromPoint(Cursor.Position).WorkingArea;
                scale=Math.Max(0.80f,Math.Min(g.DpiX/96f,Math.Min((screen.Height-70)/688f,(screen.Width-32)/770f)));
            }
            AutoScaleMode=AutoScaleMode.None;
            DoubleBuffered=true;
            ClientSize=new Size(S(770),S(688));
            FormBorderStyle=FormBorderStyle.FixedSingle;
            StartPosition=FormStartPosition.CenterScreen;
            Text="Asset Bridge   |   插件管理";
            ShowIcon=false;
            MaximizeBox=false;
            BackColor=Paper;
            Txt("Asset Bridge",89,12,187,37,26,Color.White,true);
            Txt("本机 FBX 互传与引擎同步",90,48,456,25,14,Color.FromArgb(180,203,218));
            Txt("插件管理",649,24,100,36,18,Color.White,true);
            Txt("建模软件",24,96,120,29,16,Ink,true);
            Txt("安装到当前用户的配置目录",142,98,465,26,13,Muted);
            Txt("引擎项目",24,343,120,28,16,Ink,true);
            Txt("按项目安装。从 Unity 发回模型时，请同时勾选 Unity 和建模软件。",142,344,588,25,13,Muted);
            var detect=new Detect();
            for(int i=0;i<6;i++) {
                int key=i, y=TopOf(i);
                var box=new CheckBox{Text=Package.Names[i],Font=F(15,true),ForeColor=Ink,
                    BackColor=Color.White,Cursor=Cursors.Hand,Checked=false};
                enable[i]=box;
                Place(box,41,y+7,157,26);
                var detail=Txt(detect.Status[i],58,y+32,139,24,12,Muted);
                var status=states[i]=Txt("",201,y+35,430,24,12,Muted,true);
                status.BackColor=Color.White;
                detail.BackColor=Color.White;
                var field=new ComboBox{Font=F(12),ForeColor=Ink,DropDownStyle=ComboBoxStyle.DropDown,
                                       DropDownWidth=S(600),IntegralHeight=true};
                field.Items.AddRange(Locations.Recent(i).Concat(detect.Paths[i]).Distinct(StringComparer.OrdinalIgnoreCase).Cast<object>().ToArray());
                if(field.Items.Count>0) {field.SelectedIndex=0;field.SelectionStart=field.Text.Length;}
                else {field.Text=blank[i];field.ForeColor=Muted;}
                field.Enter+=delegate{if(field.Text==blank[key]) {field.Text="";field.ForeColor=Ink;}};
                field.Leave+=delegate{if(String.IsNullOrWhiteSpace(field.Text)) {field.ForeColor=Muted;field.Text=blank[key];}};
                field.TextChanged+=delegate{
                    debounce.Stop();debounce.Start();
                    if(!String.IsNullOrWhiteSpace(field.Text) && field.Text!=blank[key]) {
                        box.Checked=true;field.ForeColor=Ink;
                        hints.SetToolTip(field,field.Text+"\n"+Package.Hints[key]);
                    }
                };
                folders[i]=field;
                Place(field,203,y+9,439,26);
                var open=ActionButton("浏览…",655,y+16,74,33,false);
                open.Click+=delegate{Browse(key);};
                box.CheckedChanged+=delegate{Count();};
                hints.SetToolTip(box,Package.Hints[i]);
                hints.SetToolTip(open,Package.Hints[i]);
                hints.SetToolTip(field,(field.Items.Count>0?field.Text+"\n":"")+Package.Hints[i]);
            }
            foot=Txt("",26,602,403,26,13,Ink,true);
            Txt("卸载前会确认范围并备份。模型和贴图保留。",26,630,395,27,13,Muted);
            var refresh=ActionButton("检测状态",421,609,97,47,false);
            refresh.Click+=delegate{Scan();};
            remove=ActionButton("卸载所选",527,609,98,47,false);
            remove.ForeColor=Color.FromArgb(173,56,42);
            remove.FlatAppearance.MouseOverBackColor=Color.MistyRose;
            remove.Click+=delegate{Uninstall();};
            debounce.Tick+=delegate{Scan();};
            FormClosed+=delegate{debounce.Dispose();};
            submit=ActionButton("",634,609,113,47,true);
            submit.Click+=delegate{Install();};
            Scan();
            ActiveControl=enable[0];
            Shown+=delegate {foreach(var field in folders) {field.SelectionStart=field.Text.Length;field.SelectionLength=0;}};
        }

        int TopOf(int i) { return i<3?130+68*i:377+68*(i-3); }
        protected override void OnPaint(PaintEventArgs e) {
            base.OnPaint(e);
            var g=e.Graphics;
            g.ScaleTransform(scale,scale);
            using(var dark=new SolidBrush(Ink)) g.FillRectangle(dark,0,0,771,86);
            g.SmoothingMode=SmoothingMode.AntiAlias;
            using(var pen=new Pen(Mint,4)) {
                pen.StartCap=pen.EndCap=LineCap.Round;
                g.DrawLine(pen,29,34,70,34);
                g.DrawArc(pen,32,35,35,43,180,180);
                g.DrawLine(pen,32,27,32,59);
                g.DrawLine(pen,67,27,67,59);
            }
            using(var edge=new Pen(Rule,1)) {
                for(int i=0;i<6;i++) {
                    g.FillRectangle(Brushes.White,24,TopOf(i),722,64);
                    g.DrawRectangle(edge,24,TopOf(i),722,64);
                }
                g.DrawLine(edge,24,591,746,591);
            }
        }
        void Count() {
            int n=enable.Count(b=>b.Checked);
            submit.Enabled=n!=0;
            submit.Text="安装所选插件";
            remove.Enabled=n!=0;
            foot.Text="已选择 "+n+" 项   ·   请先保存工作并关闭对应软件";
        }
        void Scan() {
            debounce.Stop();
            for(int i=0;i<6;i++){
                var path=folders[i].Text;
                var label=states[i];
                label.ForeColor=Muted;
                hints.SetToolTip(label,"");
                if(path==blank[i] || String.IsNullOrWhiteSpace(path)){
                    label.Text=i<3?"请选择用户目录":"请选择项目";
                    continue;
                }
                try {
                    var p=Package.Inspect(Package.Names[i],path);
                    label.Text=p.State;
                    label.ForeColor=p.State=="已安装"?Teal:p.State=="未安装"?Muted:Color.DarkGoldenrod;
                    hints.SetToolTip(label,"已识别 "+p.Installed.Count+" 个文件。安装状态不代表已在软件内启用。");
                }catch(Exception e){
                    label.ForeColor=Color.Firebrick;
                    label.Text=e.Message.Contains("本地修改")?"文件已修改 · 已保护":"请检查目录或文件";
                    hints.SetToolTip(label,e.Message);
                }
            }
            Count();
        }
        void Uninstall(){
            var plan=new Removal();
            try{
                for(int i=0;i<6;i++) if(enable[i].Checked) plan.Add(Package.Names[i],folders[i].Text);
                if(plan.Count==0){
                    MessageBox.Show(this,"所选位置没有已安装的插件。","Asset Bridge");
                    return;
                }
                string backup=Locations.Backup();
                if(MessageBox.Show(this,"请先关闭对应软件。确认卸载以下插件？\n\n"+plan.Summary+
                    "\n\n仅移走已识别的插件文件，保留资产、贴图和绑定记录。\n备份位置\n"+backup,
                    "确认卸载",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return;
                plan.Apply(backup);
                MessageBox.Show(this,"卸载完成，已备份 "+plan.Count+" 个文件。\n"+backup+
                    "\n\n重新勾选并安装即可恢复使用。","Asset Bridge");
            } catch(Exception e){
                MessageBox.Show(this,e.Message,"卸载未完成",MessageBoxButtons.OK,MessageBoxIcon.Warning);
            } finally{Scan();}
        }
        void Browse(int key) {
            using(var folder=new FolderBrowserDialog {Description=Package.Hints[key],ShowNewFolderButton=false}) {
                if(Directory.Exists(folders[key].Text)) folder.SelectedPath=folders[key].Text;
                if(folder.ShowDialog(this)==DialogResult.OK) {
                    folders[key].Text=folder.SelectedPath;
                    enable[key].Checked=true;
                    folders[key].SelectionStart=folders[key].Text.Length;
                }
            }
        }
        void Install() {
            var selected=Enumerable.Range(0,6).Where(i=>enable[i].Checked).ToList();
            if(selected.Count==0) return;
            UseWaitCursor=true;
            submit.Enabled=false;
            try {
                var bundle=new Package();
                foreach(int index in selected) bundle.Add(Package.Names[index],folders[index].Text);
                bundle.Apply();
                foreach(int i in selected) Locations.Save(i,folders[i].Text);
                string result=bundle.Count>0?"安装完成。已安装或更新 "+bundle.Count+" 个文件。":"所选插件已安装，文件均为当前版本。";
                MessageBox.Show(this,result+"\n\n"+String.Join("\n\n",selected.Select(i=>Package.After[i])),
                                "Asset Bridge",MessageBoxButtons.OK,MessageBoxIcon.Information);
            } catch(Exception ex) {
                MessageBox.Show(this,ex.Message+"\n\n请核对所选目录后重试，已经装好的相同文件会自动跳过。",
                    "安装未完成",MessageBoxButtons.OK,MessageBoxIcon.Warning);
            } finally {
                UseWaitCursor=false;
                Scan();
            }
        }
    }
    internal static class Program {
        [STAThread]
        static void Main() {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try {Application.Run(new Window());}
            catch(Exception e) {MessageBox.Show(e.Message,"Asset Bridge",MessageBoxButtons.OK,MessageBoxIcon.Warning);}
        }
    }
}
