'use client';
import {useSyncExternalStore} from 'react';
import {brainSnapshot,subscribeBrain} from './lifecycle';
const empty={slots:null,operation:null} as const;
export function useBrainLifecycle(){return useSyncExternalStore(subscribeBrain,brainSnapshot,()=>empty);}
