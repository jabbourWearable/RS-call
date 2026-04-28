import { Routes } from '@angular/router';
import { FrontPagesComponent } from './app/front-pages/front-pages.component';
import { HomeComponent } from './app/front-pages/home/home.component';
import { FeaturesComponent } from './app/front-pages/features/features.component';
import { FaqComponent } from './app/front-pages/faq/faq.component';
import { ContactComponent } from './app/front-pages/contact/contact.component';

export const routes: Routes = [
    {
        path: '',
        component: FrontPagesComponent,
        children: [
            { path: '', component: HomeComponent },
            { path: 'features', component: FeaturesComponent },
            { path: 'faq', component: FaqComponent },
            { path: 'contact', component: ContactComponent },
        ]
    },
    { path: '**', redirectTo: '' }
];
