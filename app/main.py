from fastapi import FastAPI, HTTPException, status, Response, Depends
from pydantic import BaseModel, HttpUrl
import psycopg2
from psycopg2.extras import RealDictCursor
import time  
from . import models
from sqlalchemy.orm import Session
from .database import engine, get_db


app = FastAPI()

# ---------------------------------------------------------------
# This auto-creates all tables defined in models.py if they don't exist.
# Similar to running migrations in Django — but automatic here.
# ---------------------------------------------------------------
models.Base.metadata.create_all(bind=engine)


# ---------------------------------------------------------------
# Pydantic BaseModel = Django REST Framework Serializer
# It validates incoming request data automatically.
# HttpUrl ensures the website field is a valid URL format.
# ---------------------------------------------------------------
class Course(BaseModel):
    name: str
    instructor: str
    duration: float
    website: HttpUrl


# ---------------------------------------------------------------
# RAW psycopg2 CONNECTION (Direct DB driver — no ORM)
# RealDictCursor makes query results return as dicts {col: val}
# instead of plain tuples. Easier to work with.
# The while True + time.sleep(2) retries until DB is ready —
# useful when running with Docker where DB may start late.
# ---------------------------------------------------------------
while True:
    try:
        conn = psycopg2.connect(
            host="localhost", database="aiquest",
            user="postgres", password="1234",
            cursor_factory=RealDictCursor
        )
        cursor = conn.cursor()
        print('Successfully connected Database')
        break
    except Exception as error:
        print('Database connection failed')
        print("Error:", error)
        time.sleep(2)


# ---------------------------------------------------------------
# RAW SQL approach — using psycopg2 cursor directly.
# %s placeholders prevent SQL injection (never use f-strings in SQL).
# RETURNING * gives back the newly inserted row.
# conn.commit() is required to save changes — psycopg2 is not auto-commit.
# ---------------------------------------------------------------
@app.post("/post")  
def create_post(post: Course):
    cursor.execute(
        """INSERT INTO course(name, instructor, duration, website)
           VALUES (%s,%s,%s,%s) RETURNING *""",
        (post.name, post.instructor, post.duration, str(post.website))
    )
    new_post = cursor.fetchone()
    conn.commit()
    return {"data": new_post}


# ---------------------------------------------------------------
# SQLAlchemy ORM approach — equivalent to Django's Model.objects.create()
# db: Session = Depends(get_db) is FastAPI's Dependency Injection.
# Depends() is like Django's get_object_or_404 helper but more flexible —
# it manages the DB session lifecycle automatically per request.
# db.refresh(new_course) reloads the object from DB to get auto-generated
# fields like id, created_at, etc.
# ---------------------------------------------------------------
@app.post('/courses')
def create_course(course: Course, db: Session = Depends(get_db)):
    new_course = models.Course(
        name=course.name,
        instructor=course.instructor,
        duration=course.duration,
        website=str(course.website)
    )
    db.add(new_course)
    db.commit()
    db.refresh(new_course)
    return {"Course": new_course}


@app.get("/course")
def studymart():
    return {"course": "Django & Backend API development with python"}


# ---------------------------------------------------------------
# NOTE: You have TWO @app.get("/") routes defined.
# FastAPI will only use the FIRST one — the second is silently ignored.
# Always make sure route paths are unique.
# ---------------------------------------------------------------
@app.get("/")
def aiquest():
    cursor.execute("""SELECT * FROM course""")
    data = cursor.fetchall()
    return {"Data": data}


# ---------------------------------------------------------------
# ORM equivalent of: Course.objects.all() in Django
# ---------------------------------------------------------------
@app.get("/coursealchemy")
def course_alchemy(db: Session = Depends(get_db)):
    courses = db.query(models.Course).all()
    return {"Course": courses}


# ---------------------------------------------------------------
# Path parameter — {id} in the URL is captured and passed as int.
# FastAPI auto-validates type. If you pass a string like /course/abc
# it will return a 422 Unprocessable Entity error automatically.
# ---------------------------------------------------------------
@app.get("/course/{id}")
def get_course(id: int):
    cursor.execute("""SELECT * FROM course WHERE id = %s""", (str(id),))
    course = cursor.fetchone()
    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Course with id:{id} was not found"
        )
    return {"course_detail": course}


# ---------------------------------------------------------------
# BUG: The delete endpoint returns HTTP_404 on success — should be
# HTTP_204_NO_CONTENT. The status_code in the decorator sets the
# *default* success code, but the explicit Response() overrides it.
# Fix: return Response(status_code=status.HTTP_204_NO_CONTENT)
# ---------------------------------------------------------------
@app.delete("/course/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_course(id: int):
    cursor.execute("""DELETE FROM course WHERE id = %s RETURNING *""", (str(id),))
    deleted_course = cursor.fetchone()
    conn.commit()
    if deleted_course is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"course with id: {id} does not exist"
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)  # ← FIXED


# ---------------------------------------------------------------
# ORM delete — db.query().filter() = Django's .filter() queryset.
# synchronize_session=False is a SQLAlchemy performance option —
# tells it not to sync the Python session after delete (safe here).
# ---------------------------------------------------------------
@app.delete("/aiquest_course_delete/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_aiquest_course(id: int, db: Session = Depends(get_db)):
    course_query = db.query(models.Course).filter(models.Course.id == id)
    course = course_query.first()
    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"course with id: {id} does not exist"
        )
    course_query.delete(synchronize_session=False)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------
# PUT replaces the entire resource (all fields required).
# PATCH would be for partial updates — FastAPI supports both.
# str(course.website) is needed because Pydantic v2 returns
# HttpUrl as an object, not a plain string — must cast for psycopg2/SQLAlchemy.
# ---------------------------------------------------------------
@app.put("/course/{id}")
def update_course(id: int, course: Course):
    cursor.execute(
        """UPDATE course SET name=%s, instructor=%s, duration=%s, website=%s
           WHERE id=%s RETURNING *""",
        (course.name, course.instructor, course.duration, str(course.website), str(id))
    )
    updated_course = cursor.fetchone()
    conn.commit()
    if updated_course is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"course with id: {id} does not exist"
        )
    return {"data": updated_course}


# ---------------------------------------------------------------
# model_dump() = Pydantic v2 method to convert model to dict.
# (In Pydantic v1 this was called .dict())
# Used here to pass all fields at once to SQLAlchemy's .update()
# ---------------------------------------------------------------
@app.put("/aiquest_course/{id}")
def update_aiquest_course(id: int, updated_course: Course, db: Session = Depends(get_db)):
    course_query = db.query(models.Course).filter(models.Course.id == id)
    course = course_query.first()
    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"course with id: {id} does not exist"
        )
    update_data = updated_course.model_dump()
    update_data["website"] = str(update_data["website"])
    course_query.update(update_data, synchronize_session=False)
    db.commit()
    db.refresh(course)
    return {"Course_detail": course}