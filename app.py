import csv, io, os, secrets
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, send_file
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import select, text
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4

ROOT=Path(__file__).parent
app=Flask(__name__)
secret=os.environ.get('SECRET_KEY')
if not secret:
    path=ROOT/'data'/'.secret'
    if not path.exists():
        path.write_text(secrets.token_hex(32)); path.chmod(0o600)
    secret=path.read_text()
app.config.update(SECRET_KEY=secret, SQLALCHEMY_DATABASE_URI=os.environ.get('DATABASE_URL','sqlite:///'+str(ROOT/'data'/'results.db')), SQLALCHEMY_TRACK_MODIFICATIONS=False, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=os.environ.get('APP_ENV')=='production', PERMANENT_SESSION_LIFETIME=timedelta(hours=8), MAX_CONTENT_LENGTH=2*1024*1024)
db=SQLAlchemy(app); csrf=CSRFProtect(app)
limiter=Limiter(get_remote_address, app=app, storage_uri=os.environ.get('RATELIMIT_STORAGE_URI','memory://'))

class User(db.Model):
    id=db.Column(db.Integer,primary_key=True)
    email=db.Column(db.String(180),unique=True,nullable=False)
    name=db.Column(db.String(180),nullable=False)
    password=db.Column(db.String(255),nullable=False)
    role=db.Column(db.String(20),nullable=False)
    student_id=db.Column(db.Integer,db.ForeignKey('student.id'))
class Student(db.Model):
    id=db.Column(db.Integer,primary_key=True)
    registration=db.Column(db.String(60),unique=True,nullable=False)
    roll=db.Column(db.String(40),nullable=False)
    name=db.Column(db.String(180),nullable=False)
    department=db.Column(db.String(120),default='Computer Science')
    section=db.Column(db.String(40),default='CSE 1')
    email=db.Column(db.String(180),default='')
    active=db.Column(db.Boolean,default=True)
class Subject(db.Model):
    id=db.Column(db.Integer,primary_key=True)
    code=db.Column(db.String(40),unique=True,nullable=False)
    name=db.Column(db.String(180),nullable=False)
    credits=db.Column(db.Float,default=3)
    maximum=db.Column(db.Float,default=100)
    pass_marks=db.Column(db.Float,default=40)
    teacher_id=db.Column(db.Integer,db.ForeignKey('user.id'))
    section=db.Column(db.String(40),default='CSE 1')
class Result(db.Model):
    id=db.Column(db.Integer,primary_key=True)
    student_id=db.Column(db.Integer,db.ForeignKey('student.id'),nullable=False,index=True)
    year=db.Column(db.String(20),default='2026–2027')
    semester=db.Column(db.Integer,default=1)
    status=db.Column(db.String(20),default='Draft',nullable=False)
    published=db.Column(db.DateTime)
    student=db.relationship(Student)
    __table_args__=(db.UniqueConstraint('student_id','year','semester'),)
class Mark(db.Model):
    id=db.Column(db.Integer,primary_key=True)
    result_id=db.Column(db.Integer,db.ForeignKey('result.id'),nullable=False)
    subject_id=db.Column(db.Integer,db.ForeignKey('subject.id'),nullable=False)
    score=db.Column(db.Float,nullable=False)
    subject=db.relationship(Subject)
    __table_args__=(db.UniqueConstraint('result_id','subject_id'),)
class Audit(db.Model):
    id=db.Column(db.Integer,primary_key=True)
    actor=db.Column(db.String(180),nullable=False)
    action=db.Column(db.String(100),nullable=False)
    detail=db.Column(db.Text,nullable=False)
    created=db.Column(db.DateTime,default=datetime.utcnow)
class Grade(db.Model):
    id=db.Column(db.Integer,primary_key=True)
    minimum=db.Column(db.Float,unique=True,nullable=False)
    label=db.Column(db.String(10),nullable=False)
    point=db.Column(db.Float,nullable=False)

def current_user(): return db.session.get(User,session.get('uid')) if session.get('uid') else None
def access(*roles):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*a,**kw):
            user=current_user()
            if not user: return redirect(url_for('login'))
            if roles and user.role not in roles: abort(403)
            return fn(*a,**kw)
        return wrapped
    return decorate

def log(action,detail):
    u=current_user(); db.session.add(Audit(actor=u.email if u else 'System',action=action,detail=str(detail)))
def number(value,minimum=0,maximum=100000):
    import math
    try: value=float(value)
    except (ValueError,TypeError): raise ValueError('Enter a valid number')
    if not math.isfinite(value) or not minimum<=value<=maximum: raise ValueError(f'Value must be between {minimum} and {maximum}')
    return value

def calculation(result):
    marks=db.session.scalars(select(Mark).where(Mark.result_id==result.id)).all()
    rules=db.session.scalars(select(Grade).order_by(Grade.minimum.desc())).all()
    rows=[]; total=maximum=credits=weighted=0; passed=True
    for mark in marks:
        s=mark.subject; pct=mark.score/s.maximum*100
        rule=next(r for r in rules if pct>=r.minimum)
        ok=mark.score>=s.pass_marks; point=rule.point if ok else 0
        rows.append(dict(subject=s,score=mark.score,grade=rule.label if ok else 'F',point=point))
        total+=mark.score; maximum+=s.maximum; credits+=s.credits; weighted+=s.credits*point; passed &= ok
    expected=db.session.scalar(select(db.func.count(Subject.id)).where(Subject.section==result.student.section))
    complete=len(rows)==expected and expected>0
    return dict(rows=rows,total=total,maximum=maximum,percentage=total/maximum*100 if maximum else 0,gpa=weighted/credits if credits else None,credits=credits,weighted=weighted,passed=passed and complete,complete=complete)

def result_access(r):
    u=current_user()
    if u.role=='Student' and (r.student_id!=u.student_id or r.status!='Published'): abort(403)
    if u.role=='Teacher':
        count=db.session.scalar(select(db.func.count(Subject.id)).where(Subject.teacher_id==u.id,Subject.section==r.student.section))
        if not count: abort(403)

@app.context_processor
def context(): return dict(user=current_user())
@app.after_request
def headers(response):
    response.headers['X-Content-Type-Options']='nosniff'; response.headers['X-Frame-Options']='DENY'
    response.headers['Content-Security-Policy']="default-src 'self'; style-src 'self'; script-src 'self'; form-action 'self'; frame-ancestors 'none'"
    response.headers['Cache-Control']='no-store'
    response.headers['Referrer-Policy']='same-origin'
    if app.config['SESSION_COOKIE_SECURE']:
        response.headers['Strict-Transport-Security']='max-age=31536000'
    return response
@app.errorhandler(ValueError)
def invalid(error):
    db.session.rollback(); return render_template('error.html',message=str(error)),400
@app.errorhandler(403)
def forbidden(error): return render_template('error.html',message='You do not have access to this record.'),403
@app.route('/login',methods=['GET','POST'])
@limiter.limit('120 per minute', methods=['POST'])
@limiter.limit('10 per minute', key_func=lambda: (request.form.get('email','').strip().lower()[:180].removesuffix('@results.local')), methods=['POST'])
def login():
    if request.method=='POST':
        identifier = request.form.get('email', '').strip().lower()
        email = identifier
        if identifier == 'admin' or (identifier.startswith(('teacher', 'student')) and identifier.isascii() and identifier.isalnum()):
            email = identifier + '@results.local'
        u = db.session.scalar(select(User).where(User.email == email))
        if u and check_password_hash(u.password,request.form.get('password','')):
            session.clear(); session['uid']=u.id; session.permanent=True; log('Login','Successful authentication'); db.session.commit(); return redirect('/')
        flash('Invalid credentials','error')
    return render_template('login.html')
@app.post('/logout')
@access()
def logout():
    log('Logout','Session ended'); db.session.commit(); session.clear(); return redirect('/login')
@app.get('/')
@access()
def dashboard():
    u=current_user()
    query=select(Result)
    if u.role=='Student': query=query.where(Result.student_id==u.student_id,Result.status=='Published')
    elif u.role=='Teacher': query=query.join(Student).where(Student.section.in_(select(Subject.section).where(Subject.teacher_id==u.id)))
    results=db.session.scalars(query.order_by(Result.id.desc())).all()
    return render_template('dashboard.html',results=results[:8],student_count=db.session.scalar(select(db.func.count(Student.id))) if u.role=='Admin' else len({r.student_id for r in results}),subject_count=db.session.scalar(select(db.func.count(Subject.id))),published=sum(r.status=='Published' for r in results),pending=sum(r.status!='Published' for r in results))
@app.route('/students',methods=['GET','POST'])
@access('Admin','Teacher')
def students():
    u=current_user()
    if request.method=='POST':
        if u.role!='Admin': abort(403)
        name=request.form.get('name','').strip(); registration=request.form.get('registration','').strip()
        if not name or not registration: raise ValueError('Name and registration number are required')
        if db.session.scalar(select(Student).where(Student.registration==registration)): raise ValueError('Registration number already exists')
        s=Student(name=name,registration=registration,roll=request.form.get('roll',registration),section=request.form.get('section','CSE 1'),email=request.form.get('email',''))
        db.session.add(s); db.session.flush(); db.session.add(Result(student_id=s.id)); log('Student created',registration); db.session.commit(); flash('Student added'); return redirect('/students')
    q=request.args.get('q',''); query=select(Student).where(Student.active.is_(True))
    if u.role=='Teacher': query=query.where(Student.section.in_(select(Subject.section).where(Subject.teacher_id==u.id)))
    if q: query=query.where(db.or_(Student.name.ilike('%'+q+'%'),Student.registration.ilike('%'+q+'%'),Student.roll.ilike('%'+q+'%')))
    page=max(1,request.args.get('page',1,type=int)); count=db.session.scalar(select(db.func.count()).select_from(query.subquery()))
    return render_template('students.html',students=db.session.scalars(query.order_by(Student.roll).limit(20).offset((page-1)*20)),q=q,page=page,count=count)
@app.post('/students/<int:sid>/archive')
@access('Admin')
def archive(sid):
    s=db.get_or_404(Student,sid); s.active=False; log('Student archived',s.registration); db.session.commit(); return redirect('/students')
@app.route('/subjects',methods=['GET','POST'])
@access('Admin','Teacher')
def subjects():
    u=current_user()
    if request.method=='POST':
        if u.role!='Admin': abort(403)
        maximum=number(request.form.get('maximum'),1)
        code=request.form.get('code','').strip(); name=request.form.get('name','').strip()
        if not code or not name: raise ValueError('Code and name are required')
        if db.session.scalar(select(Subject).where(Subject.code==code)): raise ValueError('Subject code already exists')
        db.session.add(Subject(code=code,name=name,credits=number(request.form.get('credits'),0,20),maximum=maximum,pass_marks=number(request.form.get('pass_marks'),0,maximum),teacher_id=request.form.get('teacher_id',type=int),section='CSE 1'))
        log('Subject created',code); db.session.commit(); flash('Subject created'); return redirect('/subjects')
    query=select(Subject)
    if u.role=='Teacher': query=query.where(Subject.teacher_id==u.id)
    return render_template('subjects.html',subjects=db.session.scalars(query).all(),teachers=db.session.scalars(select(User).where(User.role=='Teacher')).all())
@app.route('/marks',methods=['GET','POST'])
@access('Admin','Teacher')
def marks():
    u=current_user(); query=select(Subject)
    if u.role=='Teacher': query=query.where(Subject.teacher_id==u.id)
    subjects=db.session.scalars(query).all(); sid=request.values.get('subject',type=int)
    subject=next((s for s in subjects if s.id==sid),subjects[0] if subjects else None)
    results=db.session.scalars(select(Result).join(Student).where(Student.section==subject.section,Student.active.is_(True)).order_by(Student.roll)).all() if subject else []
    if request.method=='POST':
        if not subject or sid!=subject.id: abort(403)
        for r in results:
            value=request.form.get('score_'+str(r.id),'').strip()
            if not value: continue
            if r.status in ['Approved','Published']: continue
            score=number(value,0,subject.maximum)
            m=db.session.scalar(select(Mark).where(Mark.result_id==r.id,Mark.subject_id==subject.id))
            before=m.score if m else None
            if m: m.score=score
            else: db.session.add(Mark(result_id=r.id,subject_id=subject.id,score=score))
            log('Marks updated',f'Result {r.id}; {subject.code}: {before} -> {score}')
        db.session.commit(); flash('Marks saved'); return redirect(url_for('marks',subject=subject.id))
    scores={m.result_id:m.score for m in db.session.scalars(select(Mark).where(Mark.subject_id==subject.id)).all()} if subject else {}
    return render_template('marks.html',subjects=subjects,subject=subject,results=results,scores=scores)
@app.get('/results')
@access()
def results():
    u=current_user(); query=select(Result)
    if u.role=='Student': query=query.where(Result.student_id==u.student_id,Result.status=='Published')
    if u.role=='Teacher': query=query.join(Student).where(Student.section.in_(select(Subject.section).where(Subject.teacher_id==u.id)))
    status=request.args.get('status','')
    if status: query=query.where(Result.status==status)
    return render_template('results.html',results=db.session.scalars(query.order_by(Result.id)).all(),status=status)
@app.get('/results/<int:rid>')
@access()
def result(rid):
    r=db.get_or_404(Result,rid); result_access(r)
    return render_template('result.html',r=r,c=calculation(r))
@app.post('/results/<int:rid>/transition')
@access('Admin')
def transition(rid):
    r=db.session.scalar(select(Result).where(Result.id==rid).with_for_update())
    if not r: abort(404)
    action=request.form.get('action'); allowed={'Draft':'Submitted','Submitted':'Approved','Approved':'Published'}
    if action=='Reopen':
        reason=request.form.get('reason','').strip()
        if not reason: raise ValueError('A reason is required to reopen a result')
        r.status='Draft'; r.published=None; log('Result reopened',f'{rid}: {reason}')
    else:
        if allowed.get(r.status)!=action: raise ValueError('Invalid lifecycle transition')
        if not calculation(r)['complete']: raise ValueError('Enter every subject mark before submitting')
        r.status=action
        if action=='Published': r.published=datetime.utcnow()
        log('Result '+action,str(rid))
    db.session.commit(); return redirect(url_for('result',rid=rid))
@app.get('/results/<int:rid>/pdf')
@access()
def pdf(rid):
    r=db.get_or_404(Result,rid); result_access(r); c=calculation(r)
    buffer=io.BytesIO(); p=canvas.Canvas(buffer,pagesize=A4); p.setTitle('Student result sheet')
    p.setFont('Helvetica-Bold',22); p.drawString(45,790,'CSE 1 | Academic Results')
    p.setFont('Helvetica',11)
    for y,line in [(755,r.student.name),(735,f'{r.student.registration} | Roll {r.student.roll}'),(715,f'{r.year} / Semester {r.semester} / {r.status}')]: p.drawString(45,y,line)
    if 'DEMO' in r.year: p.drawString(45,695,'SYNTHETIC DEMO - not actual student performance')
    y=670
    for row in c['rows']:
        p.drawString(45,y,f"{row['subject'].code}  {row['subject'].name[:35]}")
        p.drawRightString(550,y,f"{row['score']:g}/{row['subject'].maximum:g}   {row['grade']}"); y-=26
        if y<100: p.showPage(); p.setFont('Helvetica',11); y=780
    p.drawString(45,y-25,f"Total {c['total']:g}/{c['maximum']:g}   Percentage {c['percentage']:.2f}%   GPA {c['gpa'] or 0:.2f}")
    p.drawString(45,y-50,'Pass' if c['passed'] else 'Fail / Incomplete'); p.drawString(45,65,'Authorized signature: ____________________')
    p.save(); buffer.seek(0); return send_file(buffer,mimetype='application/pdf',as_attachment=True,download_name=f'result-{r.student.registration}.pdf')
@app.get('/export/students.csv')
@access('Admin')
def export():
    out=io.StringIO(); writer=csv.writer(out); writer.writerow(['registration','roll','name','department','class'])
    for s in db.session.scalars(select(Student).order_by(Student.id)):
        writer.writerow(["'"+str(v) if str(v).startswith(('=','+','-','@')) else v for v in [s.registration,s.roll,s.name,s.department,s.section]])
    return send_file(io.BytesIO(out.getvalue().encode()),mimetype='text/csv',as_attachment=True,download_name='students.csv')
@app.get('/audit')
@access('Admin')
def audit(): return render_template('audit.html',logs=db.session.scalars(select(Audit).order_by(Audit.id.desc()).limit(200)).all())
@app.get('/api/health')
def health():
    try: db.session.execute(text('SELECT 1')); return {'status':'ok'},200
    except Exception: db.session.rollback(); return {'status':'unavailable'},503

@app.cli.command('init-db')
def initialize():
    db.create_all()
    if db.session.scalar(select(User.id).limit(1)): print('Already initialized'); return
    password=secrets.token_urlsafe(14)
    admin=User(email='admin@results.local',name='Academic Administrator',role='Admin',password=generate_password_hash(password, method="pbkdf2:sha256:1000000")); db.session.add(admin)
    teachers=[User(email=f'teacher{i}@results.local',name=n,role='Teacher',password=generate_password_hash(password, method="pbkdf2:sha256:1000000")) for i,n in [(1,'Dr. Ananya Rao'),(2,'Prof. Vikram Kumar')]]
    db.session.add_all(teachers); db.session.flush()
    for minimum,label,point in [(90,'A+',10),(80,'A',9),(70,'B+',8),(60,'B',7),(50,'C',6),(40,'D',5),(0,'F',0)]: db.session.add(Grade(minimum=minimum,label=label,point=point))
    for i,(code,name,credits) in enumerate([('CS101','Programming Fundamentals',4),('MA101','Engineering Mathematics',4),('CS102','Digital Logic',3),('EN101','Communication Skills',2),('CS103','Programming Laboratory',2)]):
        db.session.add(Subject(code=code,name=name,credits=credits,teacher_id=teachers[i%2].id))
    names=(ROOT/'data'/'students.txt').read_text().splitlines()
    for i,name in enumerate(names,1):
        s=Student(name=name,registration=f'CSE1-{i:03}',roll=f'{i:03}',section='CSE 1'); db.session.add(s); db.session.flush(); db.session.add(Result(student_id=s.id))
        if i==1: db.session.add(User(email='student1@results.local',name=name,role='Student',student_id=s.id,password=generate_password_hash(password, method="pbkdf2:sha256:1000000")))
    db.session.commit()
    credentials=ROOT/'data'/'demo-credentials.txt'; credentials.write_text('Local demonstration accounts only\nadmin@results.local\nteacher1@results.local\nteacher2@results.local\nstudent1@results.local\nPassword: '+password+'\n'); credentials.chmod(0o600)
    print('Initialized 71 students. Credentials are in data/demo-credentials.txt')
