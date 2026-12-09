import csv
from datetime import datetime, time, timedelta
from io import StringIO
from zoneinfo import ZoneInfo
from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased
from app.core.errors import AuthError
from app.modules.agencies.models import Agency
from app.modules.payments.models import Payment
from app.modules.shipments.models import Shipment, ShipmentPrice


def safe_cell(value):
    text = str(value or "")
    if text.lstrip().startswith(("=","+","-","@")) or any(c in text for c in ("\r","\n","\t")):
        return "'" + text.replace("\r"," ").replace("\n"," ").replace("\t"," ")
    return text


def operational_csv(session, actor, *, from_date, to_date, agency_id=None, status=None, code=None):
    if to_date < from_date or (to_date-from_date).days > 30:
        raise AuthError("REPORT_RANGE_INVALID", "El reporte admite un rango inclusivo de hasta 31 días.", status_code=422)
    if actor.role.role_name != "ADMIN":
        if agency_id is not None and agency_id != actor.agency_id:
            raise AuthError("RESOURCE_NOT_FOUND","No se encontró la agencia autorizada.",status_code=404)
        agency_id = actor.agency_id
    origin, destination = aliased(Agency),aliased(Agency)
    paid = select(Payment.amount).where(Payment.shipment_id == Shipment.shipment_id,Payment.payment_status == "APPROVED").scalar_subquery()
    created_at = func.coalesce(Shipment.registered_at,Shipment.pre_registered_at)
    tz = ZoneInfo("America/Lima")
    statement = select(Shipment.shipment_code,Shipment.pre_registration_code,Shipment.shipment_status,
        origin.agency_code,destination.agency_code,Shipment.collection_mode,Shipment.weight_kg,ShipmentPrice.total,paid,created_at
    ).join(ShipmentPrice,ShipmentPrice.shipment_id == Shipment.shipment_id).join(origin,origin.agency_id == Shipment.origin_agency_id
    ).join(destination,destination.agency_id == Shipment.destination_agency_id).where(
        created_at >= datetime.combine(from_date,time.min,tzinfo=tz),
        created_at < datetime.combine(to_date+timedelta(days=1),time.min,tzinfo=tz),
    )
    if agency_id is not None:
        statement = statement.where(or_(Shipment.origin_agency_id == agency_id,Shipment.destination_agency_id == agency_id))
    if status:
        statement = statement.where(Shipment.shipment_status == status)
    if code:
        statement = statement.where(or_(Shipment.shipment_code == code,Shipment.pre_registration_code == code))
    rows = list(session.execute(statement.order_by(Shipment.shipment_id).limit(10001)))
    if len(rows)>10000:
        raise AuthError("REPORT_TOO_LARGE","Reduce los filtros; el reporte no se exportó parcialmente.",status_code=422)
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(["Código","Estado","Agencia origen","Agencia destino","Cobro","Peso kg","Total PEN","Cobrado PEN","Fecha Lima"])
    for shipment_code,pre_code,state,origin_code,dest_code,collection,weight,total,approved,when in rows:
        writer.writerow([safe_cell(cell) for cell in (
            shipment_code or pre_code,state,origin_code,dest_code,collection,f"{weight:.2f}",f"{total:.2f}",
            f"{approved:.2f}" if approved is not None else "0.00",when.astimezone(tz).isoformat(),
        )])
    return buffer.getvalue().encode("utf-8-sig")
