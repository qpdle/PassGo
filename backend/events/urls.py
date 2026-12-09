from django.urls import path
from . import api

urlpatterns = [
    path("events/", api.EventList.as_view()),
    path("me/events/", api.MyEvents.as_view()),
    path("events/<int:event_id>/", api.EventDetail.as_view()),
    path("events/<int:event_id>/publish/", api.EventPublish.as_view()),
    path("events/<int:event_id>/cancel/", api.EventCancel.as_view()),
    path("venues/", api.VenueList.as_view()),
    path("venues/<int:venue_id>/", api.VenueDetail.as_view()),
    path("venues/<int:venue_id>/rooms/", api.RoomList.as_view()),
    path("venues/<int:venue_id>/rooms/<int:room_id>/", api.RoomDetail.as_view()),
    path("events/<int:event_id>/rooms/", api.EventRooms.as_view()),
    path(
        "events/<int:event_id>/rooms/<int:event_room_id>/",
        api.EventRoomDetail.as_view(),
    ),
    path("events/<int:event_id>/program/", api.ProgramList.as_view()),
    path(
        "events/<int:event_id>/program/<int:program_item_id>/",
        api.ProgramDetail.as_view(),
    ),
    path("events/<int:event_id>/staff/", api.StaffList.as_view()),
    path("events/<int:event_id>/staff/<int:staff_id>/", api.StaffDetail.as_view()),
]


from . import registration_api

urlpatterns += [
    path(
        "events/<int:event_id>/registrations/",
        registration_api.EventRegistrations.as_view(),
    ),
    path(
        "events/<int:event_id>/my-registration/",
        registration_api.MyEventRegistration.as_view(),
    ),
    path("me/registrations/", registration_api.MyRegistrations.as_view()),
    path(
        "registrations/<int:registration_id>/cancel/",
        registration_api.RegistrationCancel.as_view(),
    ),
    path("tickets/<int:ticket_id>/", registration_api.TicketDetail.as_view()),
]


from . import checkin_api

urlpatterns += [
    path("me/check-in-events/", checkin_api.MyCheckInEvents.as_view()),
    path("events/<int:event_id>/check-ins/", checkin_api.ConfirmCheckIn.as_view()),
    path(
        "events/<int:event_id>/scan-attempts/", checkin_api.EventScanAttempts.as_view()
    ),
]
