"""Progress, specs, variance, curing, attendance, wages and assignments."""

from fastapi import APIRouter

from app.api.deps import read, write
from app.application import engineering, people

router = APIRouter(tags=["site work"])

read(router, "/progress-logs", engineering.progress_logs)
write(router, "POST", "/progress-logs", "progress.create", 201)
read(router, "/specs", engineering.specs)
write(router, "POST", "/specs", "spec.create", 201)
write(router, "POST", "/specs/{spec_id}/approve", "spec.approve")
read(router, "/engineering/variance", engineering.variance)
read(router, "/curing", engineering.curing_list)
write(router, "POST", "/curing", "curing.start", 201)
write(router, "POST", "/curing/{curing_id}/extend", "curing.extend")
write(router, "POST", "/curing/{curing_id}/rain", "curing.log_rain")

read(router, "/attendance", people.attendance)
write(router, "POST", "/attendance", "attendance.mark", 201)
read(router, "/payroll/summary", people.payroll_summary)
write(router, "POST", "/payroll/advances", "advance.create", 201)
write(router, "POST", "/payroll/close", "payroll.close", 201)

read(router, "/assignments/recommend", people.recommend)
read(router, "/assignments", people.assignments)
write(router, "POST", "/assignments", "assignment.create", 201)
write(router, "POST", "/assignments/{assignment_id}/cancel", "assignment.cancel")
