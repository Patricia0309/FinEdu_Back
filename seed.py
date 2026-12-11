"""
Datos de prueba para la base local (findedu_db).

Uso:
    venv\\Scripts\\python seed.py

Es idempotente: cada bloque comprueba si sus datos ya existen antes de insertarlos,
así que correrlo varias veces no duplica nada.

Crea:
  - Tablas (si no existen), las 10 categorías y el microcontenido inicial.
  - 2 estudiantes con contraseña conocida (hash con security.get_password_hash).
  - Estudiante 1: un periodo pasado (cerrado) y uno actual (activo),
    con ingresos y 26 gastos en varias categorías y fechas.
  - Estudiante 2: un periodo actual con 5 gastos (perfil "en proceso").
  - 3 reglas de asociación de ejemplo, solo si la tabla está vacía.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

# La app no carga .env por sí sola: lo cargamos ANTES de importar database.py,
# que lee DB_HOST / DB_USER / DB_PASS / DB_NAME con os.getenv.
from dotenv import load_dotenv

load_dotenv(".env")

from sqlalchemy.orm import Session  # noqa: E402

import crud  # noqa: E402
import models  # noqa: E402
from database import SessionLocal, engine  # noqa: E402
from security import get_password_hash  # noqa: E402

TEST_PASSWORD = "Prueba123!"  # Cumple la política de StudentCreate (número + carácter especial)

STUDENTS = [
    {"email": "estudiante1@finedu.test", "display_name": "Ana Estudiante"},
    {"email": "estudiante2@finedu.test", "display_name": "Luis Estudiante"},
]

# (días respecto al inicio del periodo, categoría, monto, nota)
# Periodo actual: solo días <= hoy (el periodo empezó hace 10 días).
CURRENT_EXPENSES_ST1 = [
    (0, "Hogar y Servicios", 1200, "Renta del cuarto (parte)"),
    (0, "Transporte", 60, "Recarga tarjeta de metro"),
    (1, "Gastos Hormiga", 35, "Café"),
    (1, "Alimentación", 180, "Súper de la semana"),
    (2, "Educación", 250, "Copias e impresiones"),
    (2, "Transporte", 45, "Camión"),
    (3, "Gastos Hormiga", 28, "Galletas y refresco"),
    (4, "Ocio y Vida Social", 220, "Cine con amigos"),
    (4, "Alimentación", 95, "Comida en la cafetería"),
    (5, "Salud y Bienestar", 150, "Farmacia"),
    (6, "Transporte", 50, "Uber de regreso"),
    (6, "Gastos Hormiga", 40, "Snacks"),
    (7, "Compras y Cuidado personal", 310, "Shampoo y artículos de higiene"),
    (8, "Ocio y Vida Social", 160, "Salida al centro"),
    (8, "Alimentación", 120, "Tacos"),
    (9, "Deudas y Obligaciones", 400, "Pago de tarjeta"),
    (10, "Educación", 180, "Libro de cálculo"),
]
PREVIOUS_EXPENSES_ST1 = [
    (1, "Hogar y Servicios", 1200, "Renta del cuarto (parte)"),
    (2, "Alimentación", 210, "Súper"),
    (4, "Transporte", 60, "Recarga tarjeta de metro"),
    (5, "Gastos Hormiga", 30, "Café"),
    (9, "Ocio y Vida Social", 350, "Concierto"),
    (12, "Educación", 120, "Material de laboratorio"),
    (15, "Alimentación", 140, "Comida rápida"),
    (20, "Compras y Cuidado personal", 280, "Ropa"),
    (25, "Transporte", 55, "Camión y metro"),
]
CURRENT_EXPENSES_ST2 = [
    (0, "Transporte", 40, "Metro"),
    (2, "Alimentación", 150, "Despensa"),
    (3, "Gastos Hormiga", 25, "Café"),
    (5, "Educación", 90, "Copias"),
    (7, "Ocio y Vida Social", 130, "Videojuego"),
]

SAMPLE_RULES = [
    # Las tres se "activan" con los gastos recientes del estudiante 1 (/analytics/me/rules)
    # y las dos primeras tienen lift > 1.2 (tip predictivo al registrar un gasto).
    {"antecedents": ["Transporte"], "consequents": ["Gastos Hormiga"], "support": 0.40, "confidence": 0.75, "lift": 1.80},
    {"antecedents": ["Ocio y Vida Social"], "consequents": ["Alimentación"], "support": 0.30, "confidence": 0.65, "lift": 1.45},
    {"antecedents": ["Educación"], "consequents": ["Transporte"], "support": 0.25, "confidence": 0.60, "lift": 1.15},
]


def day_start(d: datetime) -> datetime:
    return d.replace(hour=0, minute=0, second=0, microsecond=0)


def day_end(d: datetime) -> datetime:
    return d.replace(hour=23, minute=59, second=59, microsecond=999999)


def get_or_create_student(db: Session, email: str, display_name: str) -> tuple[models.Student, bool]:
    student = crud.get_student_by_email(db, email=email)
    if student:
        return student, False
    student = models.Student(
        email=email,
        display_name=display_name,
        hashed_password=get_password_hash(TEST_PASSWORD),
    )
    db.add(student)
    db.commit()
    db.refresh(student)
    return student, True


def add_period_with_transactions(
    db: Session,
    student: models.Student,
    start: datetime,
    end: datetime,
    total_income: float,
    expenses: list[tuple[int, str, int, str]],
    is_active: bool,
    categories: dict[str, int],
) -> int:
    # Las columnas de IncomePeriod son DateTime sin zona: se guardan en UTC "naive",
    # igual que hace crud.create_income_period. Transaction.ts sí lleva zona.
    period = models.IncomePeriod(
        total_income=total_income,
        start_date=day_start(start).replace(tzinfo=None),
        end_date=day_end(end).replace(tzinfo=None),
        student_id=student.id,
        is_active=is_active,
    )
    db.add(period)
    db.flush()

    rows = [
        models.Transaction(
            amount=Decimal(str(total_income)),
            type="income",  # Valor que usa el back (profiling.py filtra 'income')
            note="Beca / mesada del periodo",
            ts=day_start(start) + timedelta(hours=9),
            student_id=student.id,
            category_id=None,
            income_period_id=period.income_period_id,
        )
    ]
    for offset_days, category_name, amount, note in expenses:
        rows.append(
            models.Transaction(
                amount=Decimal(amount),
                type="gasto",
                note=note,
                # Nunca en el futuro: el último gasto puede caer "hoy".
                ts=min(day_start(start) + timedelta(days=offset_days, hours=13), datetime.now(timezone.utc)),
                student_id=student.id,
                category_id=categories[category_name],
                income_period_id=period.income_period_id,
            )
        )
    db.add_all(rows)
    return len(rows)


def seed_student_data(db: Session, student: models.Student, plan: list[dict], categories: dict[str, int]) -> int:
    has_periods = db.query(models.IncomePeriod).filter(models.IncomePeriod.student_id == student.id).first()
    if has_periods:
        print(f"  - {student.email}: ya tiene presupuestos, no se insertan datos.")
        return 0
    created = 0
    for p in plan:
        created += add_period_with_transactions(db, student, categories=categories, **p)
    db.commit()
    print(f"  - {student.email}: {len(plan)} presupuesto(s) y {created} transacciones creadas.")
    return created


def seed_rules(db: Session) -> None:
    if db.query(models.AssociationRule).count() > 0:
        print("  - Reglas de asociación: ya existen, no se tocan.")
        return
    db.add_all(models.AssociationRule(**r) for r in SAMPLE_RULES)
    db.commit()
    print(f"  - Reglas de asociación: {len(SAMPLE_RULES)} reglas de ejemplo creadas.")


def main() -> None:
    print(f"Conectando a: {engine.url.render_as_string(hide_password=True)}")
    models.Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        crud.create_initial_categories(db)
        crud.create_initial_microcontent(db)
        categories = {c.name: c.id for c in db.query(models.Category).all()}

        now = datetime.now(timezone.utc)
        current_start = now - timedelta(days=10)
        current_end = now + timedelta(days=19)
        previous_start = now - timedelta(days=40)
        previous_end = now - timedelta(days=11)

        print("Estudiantes:")
        st1, new1 = get_or_create_student(db, **STUDENTS[0])
        st2, new2 = get_or_create_student(db, **STUDENTS[1])
        print(f"  - {st1.email}: {'creado' if new1 else 'ya existía'}")
        print(f"  - {st2.email}: {'creado' if new2 else 'ya existía'}")

        print("Presupuestos y transacciones:")
        seed_student_data(db, st1, [
            {"start": previous_start, "end": previous_end, "total_income": 5500.0,
             "expenses": PREVIOUS_EXPENSES_ST1, "is_active": False},
            {"start": current_start, "end": current_end, "total_income": 6000.0,
             "expenses": CURRENT_EXPENSES_ST1, "is_active": True},
        ], categories)
        seed_student_data(db, st2, [
            {"start": current_start, "end": current_end, "total_income": 4000.0,
             "expenses": CURRENT_EXPENSES_ST2, "is_active": True},
        ], categories)

        print("Analítica:")
        seed_rules(db)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    print("\n=== Credenciales de prueba (POST /token, form: username / password) ===")
    for s in STUDENTS:
        print(f"  {s['email']:<28} / {TEST_PASSWORD}")


if __name__ == "__main__":
    main()
