from secrets import token_urlsafe

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from jobs.services import DISPATCHER, TECHNICIAN, claim_job, complete_job, create_job


class Command(BaseCommand):
    help = "Создать три учебные учётные записи и семь заявок"

    def handle(self, *args, **options):
        accounts = {
            "dispatcher": (DISPATCHER, "Мария", "Соколова"),
            "tech1": (TECHNICIAN, "Иван", "Ветров"),
            "tech2": (TECHNICIAN, "Лев", "Морозов"),
        }
        users, passwords = {}, {}
        User = get_user_model()
        with transaction.atomic():
            if User.objects.filter(username__in=accounts).exists():
                raise CommandError("Демо-пользователи уже существуют. Данные не изменены.")
            for login, (role, first, last) in accounts.items():
                passwords[login] = token_urlsafe(12)
                user = User.objects.create_user(
                    login, password=passwords[login], first_name=first, last_name=last
                )
                user.groups.add(Group.objects.get_or_create(name=role)[0])
                users[login] = user

            dispatcher = users["dispatcher"]
            for title, address, technician, done in [
                ("Заменить кнопку вызова", "ул. Светлая, 7", "tech1", True),
                ("Проверить щиток", "ул. Лесная, 9", "tech1", False),
                ("Починить доводчик", "пер. Садовый, 8", "tech2", False),
            ]:
                job = create_job(dispatcher, title=title, address=address)
                claim_job(job.pk, users[technician])
                if done:
                    complete_job(job.pk, users[technician])

            create_job(dispatcher, title="Проверить освещение у входа", address="ул. Лесная, 12")
            create_job(dispatcher, title="Устранить течь в подвале", address="ул. Озёрная, 6",
                       priority="urgent", description="Вход со двора, слева от второго подъезда.")
            create_job(dispatcher, title="Настроить домофон", address="пр-т Мира, 34, подъезд 3")
            create_job(dispatcher, title="Заменить ручку двери", address="ул. Полевая, 21")

        self.stdout.write("Учебные логины и пароли (показываются один раз)")
        for login, password in passwords.items():
            self.stdout.write(f"{login}  {password}")
